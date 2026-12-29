"""Conservative one-page PDF résumé editing. No document content is sent to an LLM."""
import hashlib, re
import fitz

class ResumeError(ValueError): pass

def open_template(data):
    if len(data)>20*1024*1024:raise ResumeError('Template exceeds 20 MB')
    try: doc=fitz.open(stream=data,filetype='pdf')
    except Exception as exc:raise ResumeError('Invalid PDF template') from exc
    if doc.is_encrypted or len(doc)!=1:
        doc.close();raise ResumeError('An unencrypted one-page PDF is required')
    return doc

def spans(page):
    items=[]
    for block in page.get_text('dict',flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES)['blocks']:
        for line in block.get('lines',[]):
            if tuple(line['dir'])!=(1.0,0.0):continue
            for span in line['spans']:
                if span['text'].strip():
                    items.append(span)
    return items

def inspect_template(data,description=''):
    with open_template(data) as doc:
        items=spans(doc[0])
        terms=set(re.findall(r'[a-z][a-z0-9+#.-]{2,}',description.lower()))
        return {'sha256':hashlib.sha256(data).hexdigest(),'pages':1,'spans':[
            {'index':i,'text':s['text'],'font':s['font'],'size':s['size'],
             'match':len(terms.intersection(re.findall(r'[a-z][a-z0-9+#.-]{2,}',s['text'].lower())))}
            for i,s in enumerate(items)],'note':'Keyword overlap is diagnostic, not an ATS score. Edit only verified facts.'}

def render(data,edits,source_sha):
    if hashlib.sha256(data).hexdigest()!=source_sha:raise ResumeError('Template changed; inspect it again')
    if not isinstance(edits,list) or not 1<=len(edits)<=20:raise ResumeError('Select 1–20 text spans')
    with open_template(data) as doc:
        page=doc[0]; items=spans(page); changes=[]; seen=set()
        base={'Helvetica':'helv','Helvetica-Bold':'hebo','Helvetica-Oblique':'heit','Helvetica-BoldOblique':'hebi',
              'Times-Roman':'tiro','Times-Bold':'tibo','Times-Italic':'tiit','Times-BoldItalic':'tibi',
              'Courier':'cour','Courier-Bold':'cobo','Courier-Oblique':'coit','Courier-BoldOblique':'cobi'}
        fonts=page.get_fonts(full=True)
        for edit in edits:
            if not isinstance(edit,dict) or type(edit.get('index')) is not int:raise ResumeError('Invalid edit')
            i=edit['index']; value=edit.get('text')
            if i in seen or not 0<=i<len(items) or not isinstance(value,str) or not value.strip() or len(value)>500 or re.search(r'[\r\n\x00-\x1f]',value):raise ResumeError('Invalid or repeated single-line edit')
            seen.add(i);s=items[i];old=s['text'];value=value.strip()
            if value==old:raise ResumeError('Edit does not change the selected text')
            # Keep quantities and dates unchanged; no new numbers may be invented.
            if re.findall(r'\d+(?:[.,]\d+)*',old)!=re.findall(r'\d+(?:[.,]\d+)*',value):raise ResumeError('Numbers and dates must remain identical')
            name=s['font']; rect=fitz.Rect(s['bbox'])
            if name in base:
                font=fitz.Font(fontname=base[name]); alias=base[name]; buffer=None
            else:
                matches=[f for f in fonts if f[3].split('+')[-1]==name]
                if len(matches)!=1:raise ResumeError('Cannot identify original font reliably: '+name)
                try:
                    buffer=doc.extract_font(matches[0][0])[3]
                    if not buffer:raise ValueError()
                    font=fitz.Font(fontbuffer=buffer); alias='ManningFont'+str(i)
                except Exception as exc:raise ResumeError('Original font cannot be reused: '+name) from exc
            if any(not font.has_glyph(ord(c)) for c in value if not c.isspace()):raise ResumeError('Original font does not contain all requested characters')
            size=s['size']; width=font.text_length(value,fontsize=size)
            if width>rect.width+0.15:raise ResumeError('Edited text would overflow its original bounds')
            # Reject overlap with adjacent spans, including cross-line overlaps.
            inner=fitz.Rect(rect.x0+0.1,rect.y0+0.1,rect.x1-0.1,rect.y1-0.1)
            if any(k!=i and (inner & fitz.Rect(other['bbox'])).get_area()>0.5 for k,other in enumerate(items)):
                raise ResumeError('Original text spans overlap; exact layout cannot be guaranteed')
            changes.append((s,value,alias,buffer,inner))
        oldpix=page.get_pixmap(matrix=fitz.Matrix(1,1),alpha=False)
        for s,value,alias,buffer,inner in changes:page.add_redact_annot(inner,fill=False,cross_out=False)
        page.apply_redactions(images=0,graphics=0,text=0)
        for s,value,alias,buffer,inner in changes:
            if buffer:page.insert_font(fontname=alias,fontbuffer=buffer)
            color=s.get('color',0)
            page.insert_text(s['origin'],value,fontsize=s['size'],fontname=alias,color=((color>>16&255)/255,(color>>8&255)/255,(color&255)/255))
        # Verify all unaffected text and edited text remains extractable.
        actual=page.get_text()
        for i,s in enumerate(items):
            if i not in seen and s['text'].strip() not in actual:raise ResumeError('An unchanged text span was affected; original preserved')
        for s,value,alias,buffer,inner in changes:
            if value not in actual:raise ResumeError('Edited text could not be extracted from output')
        # Verify pixels outside edited rectangles are identical. Small antialiasing margin.
        newpix=page.get_pixmap(matrix=fitz.Matrix(1,1),alpha=False)
        a,b=oldpix.samples,newpix.samples
        if (oldpix.width,oldpix.height)!=(newpix.width,newpix.height):raise ResumeError('Page dimensions changed')
        masks=[fitz.Rect(s['bbox'])+(-2,-2,2,2) for s,_,_,_,_ in changes]
        stride=oldpix.stride;n=oldpix.n
        for y in range(oldpix.height):
            if a[y*stride:(y+1)*stride]==b[y*stride:(y+1)*stride]:continue
            for x in range(oldpix.width):
                j=y*stride+x*n
                if a[j:j+n]!=b[j:j+n] and not any(r.x0<=x<=r.x1 and r.y0<=y<=r.y1 for r in masks):
                    raise ResumeError('Unexpected visual change outside selected text; original preserved')
        return doc.tobytes(garbage=4,deflate=True)
