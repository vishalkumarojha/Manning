import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';
import 'api.dart';

void main() => runApp(const ManningApp());
const _endpoint = String.fromEnvironment('MANNING_API_URL', defaultValue: 'https://personalized-manning.vercel.app');
const _releases = 'https://github.com/vishalkumarojha/Manning/releases/latest';
const _version = String.fromEnvironment('MANNING_VERSION', defaultValue: '0.4.2');
List<Map<String, dynamic>> records(dynamic value) => value is List
    ? value.whereType<Map>().map((x) => Map<String, dynamic>.from(x)).toList()
    : [];
String str(dynamic v) => v?.toString() ?? '';
String when(dynamic v) {
  final parsed = DateTime.tryParse(str(v));
  if (parsed == null) return str(v);
  final local = parsed.toLocal();
  return '${local.day.toString().padLeft(2, '0')}/${local.month.toString().padLeft(2, '0')} · ${local.hour.toString().padLeft(2, '0')}:${local.minute.toString().padLeft(2, '0')}';
}

class ManningApp extends StatelessWidget {
  const ManningApp({super.key});
  @override
  Widget build(BuildContext context) => MaterialApp(
    title: 'Manning', debugShowCheckedModeBanner: false,
    theme: palette(false), darkTheme: palette(true),
    home: const Workspace(),
  );
  ThemeData palette(bool dark) {
    final scheme = ColorScheme.fromSeed(seedColor: const Color(0xff6c63ff),
      brightness: dark ? Brightness.dark : Brightness.light,
      primary: Color(dark ? 0xffbebaff : 0xff5044ca),
      surface: Color(dark ? 0xff25253e : 0xffffffff),
      onSurface: Color(dark ? 0xffffffff : 0xff2c3e50));
    return ThemeData(colorScheme: scheme,
      scaffoldBackgroundColor: Color(dark ? 0xff121212 : 0xfff8f9fa),
      cardTheme: CardThemeData(color: scheme.surface.withAlpha(228), surfaceTintColor: Colors.transparent,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(22))),
      filledButtonTheme: FilledButtonThemeData(style: FilledButton.styleFrom(
        minimumSize: const Size(48,50), shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(15)))),
      inputDecorationTheme: InputDecorationTheme(filled:true, fillColor:scheme.surface,
        contentPadding: const EdgeInsets.all(16),
        border: OutlineInputBorder(borderRadius: BorderRadius.circular(15),borderSide:BorderSide.none)),
      navigationBarTheme: NavigationBarThemeData(backgroundColor:scheme.surface,
        height:70, indicatorColor:scheme.primaryContainer));
  }
}

class Workspace extends StatefulWidget {
  const Workspace({super.key});
  @override
  State<Workspace> createState() => _WorkspaceState();
}

class _WorkspaceState extends State<Workspace> {
  final email = TextEditingController();
  final password = TextEditingController();
  final endpoint = TextEditingController(text: _endpoint);
  final message = TextEditingController();
  ManningApi? api;
  Map<String, dynamic> state = {}, planner = {}, today = {};
  List<Map<String, dynamic>> recommendations = [];
  String? error;
  String reply = '';
  bool busy = false;
  int tab = 0;
  final titles = ['Today', 'Assistant', 'Planner', 'Jobs', 'More'];

  @override
  void dispose() {
    api?.close(); email.dispose(); password.dispose(); endpoint.dispose(); message.dispose();
    super.dispose();
  }

  Future<void> run(Future<void> Function() action) async {
    if (busy) return;
    setState(() { busy = true; error = null; });
    try { await action(); }
    catch (e) { if (mounted) setState(() => error = e is ApiException ? e.message : 'Unable to reach the workspace. Check network and server settings.'); }
    finally { if (mounted) setState(() => busy = false); }
  }

  Future<void> refresh() async {
    final current = api!;
    final results = await Future.wait([
      current.request('/api/state'), current.request('/api/today'),
      current.request('/api/planner'), current.request('/api/recommendations')
    ]);
    if (!mounted) return;
    setState(() {
      state = Map<String, dynamic>.from(results[0] as Map);
      today = Map<String, dynamic>.from(results[1] as Map);
      planner = Map<String, dynamic>.from(results[2] as Map);
      recommendations = records(results[3]);
    });
  }

  Future<void> signIn() => run(() async {
    final candidate = ManningApi(endpoint.text.trim());
    try {
      await candidate.login(email.text.trim(), password.text);
      api = candidate;
      await refresh();
      password.clear();
    } catch (_) { api = null; candidate.close(); rethrow; }
  });

  Future<void> post(String path, [Object? body]) => run(() async {
    await api!.request(path, method: 'POST', body: body ?? <String, dynamic>{});
    await refresh();
  });

  Future<void> confirm(String title, String details, Future<void> Function() action) async {
    final yes = await showDialog<bool>(context: context, builder: (c) => AlertDialog(
      title: Text(title), content: SingleChildScrollView(child: SelectableText(details)),
      actions: [TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('Cancel')),
        FilledButton(onPressed: () => Navigator.pop(c, true), child: const Text('Confirm'))]));
    if (yes == true && mounted) await action();
  }

  Widget heading(String title, String subtitle) => Padding(padding: const EdgeInsets.only(bottom: 16),
    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Text(title, style: Theme.of(context).textTheme.headlineMedium?.copyWith(fontWeight: FontWeight.w700)),
      const SizedBox(height: 4), Text(subtitle, style: Theme.of(context).textTheme.bodyMedium),
    ]));
  Widget card(String title, String subtitle, {Widget? trailing, Widget? extra}) => Card(
    elevation: 2, shadowColor: Colors.black12, margin: const EdgeInsets.only(bottom: 10),
    child: Padding(padding: const EdgeInsets.all(15), child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(title, style: Theme.of(context).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w600)),
          if (subtitle.isNotEmpty) ...[const SizedBox(height: 5), Text(subtitle)]
        ])), if (trailing != null) trailing
      ]), if (extra != null) ...[const SizedBox(height: 10), extra]
    ])));
  Widget section(String title) => Padding(padding: const EdgeInsets.symmetric(vertical: 12),
    child: Text(title, style: Theme.of(context).textTheme.titleLarge));
  Widget task(Map<String, dynamic> t) => card(str(t['title']), 'Due ${str(t['due']).isEmpty ? "not set" : str(t['due'])}',
    trailing: Checkbox(value: t['done'] == true, onChanged: busy ? null : (_) => post('/api/tasks/${Uri.encodeComponent(str(t['id']))}/toggle')));
  Widget event(Map<String, dynamic> e) => card(str(e['title']), '${when(e['start'])} – ${when(e['end'])}');
  Widget approval(Map<String, dynamic> a) => card(str(a['kind']).replaceAll('_', ' '), str(a['status']),
    extra: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      SelectableText(const JsonEncoder.withIndent('  ').convert(a['payload'])),
      if (a['status'] == 'Pending') Wrap(spacing: 8, children: [
        OutlinedButton(onPressed: busy ? null : () => post('/api/approvals/${a['id']}', {'approve': false}), child: const Text('Decline')),
        FilledButton(onPressed: busy ? null : () => confirm('Approve action?', const JsonEncoder.withIndent('  ').convert(a['payload']),
          () => post('/api/approvals/${a['id']}', {'approve': true})), child: const Text('Review & approve'))
      ])
    ]));
  List<Widget> todayView() => [
    shortcuts(),
    section('Today'),
    Material(color:Theme.of(context).colorScheme.surface.withAlpha(215),borderRadius:BorderRadius.circular(22),
      child:Padding(padding:const EdgeInsets.symmetric(vertical:16),child:Row(children:[
        metric('Tasks',records(today['tasks']).length),
        metric('Events',records(today['events']).length),
        metric('Approvals',today['pending'] ?? 0)
      ]))),
    section('Task priorities'), ...groups(records(today['tasks']),taskGroup,task,'No open tasks'),
    if(records(today['events']).isNotEmpty) ...[section('Upcoming appointments'), ...records(today['events']).map(event)],
    if(records(state['approvals']).any((a)=>a['status']=='Pending')) section('Review queue'), ...records(state['approvals']).where((a) => a['status'] == 'Pending').map(approval)
  ];
  List<Widget> assistantView() => [
    heading('Ask Manning', 'Your personal context, with actions held for approval.'),
    if (reply.isNotEmpty) card('Manning', reply),
    TextField(controller: message, minLines: 2, maxLines: 5, decoration: const InputDecoration(
      labelText: 'What should we organize?', border: OutlineInputBorder())),
    const SizedBox(height: 12),
    FilledButton.icon(onPressed: busy ? null : () => run(() async {
      final q = message.text.trim(); if (q.isEmpty) return;
      final result = await api!.request('/api/chat', method: 'POST', body: {'message': q});
      if (!mounted) return;
      setState(() { reply = '${str(result['reply'])}\n\nMode: ${str(result['mode'])}'; message.clear(); });
      await refresh();
    }), icon: const Icon(Icons.send_rounded), label: const Text('Send')),
    section('Pending decisions'), ...records(state['approvals']).where((a) => a['status'] == 'Pending').map(approval)
  ];
  List<Widget> plannerView() {
    final p = planner['plan'];
    final blocks = p is Map ? records(p['blocks']) : <Map<String, dynamic>>[];
    return [
      picker(['Plan','Calendar','Deadlines'],planPage,(i)=>setState(()=>planPage=i)),
      if(planPage==1) ...groups((records(state['events'])..sort((a,b)=>str(a['start']).compareTo(str(b['start'])))),
        (e)=>str(e['status']).toLowerCase()=='cancelled' ? 'Cancelled' :
          (DateTime.tryParse(str(e['end']))?.isBefore(DateTime.now())==true ? 'Past' : 'Scheduled'),event,'No calendar events'),
      if(planPage==2) ...[
        ...groups(records(state['tasks']).where((t)=>t['done']!=true).toList(),taskGroup,task,'No open tasks'),
        ...groups(records(state['jobs']).where((j)=>str(j['deadline']).isNotEmpty).toList(),(j)=>'Job deadlines',jobRecord,'No job deadlines recorded')
      ],
      if(planPage==0) ...[
      heading('Adaptive planner', 'Review your proposed calendar before creating blocks.'),
      FilledButton(onPressed: busy ? null : () => post('/api/planner/generate', {'days': 7}), child: const Text('Generate 7-day plan')),
      if (p is Map) ...[
        section('Schedule · ${str(p['status'])}'),
        if (planner['stale'] == true) const Text('This draft is stale. Generate a new plan before approving.'),
        ...blocks.map((b) => card(str(b['title']), '${when(b['start'])} – ${when(b['end'])}')),
        ...records(p['unscheduled']).map((b) => card(str(b['title']), str(b['reason']))),
        if (p['status'] == 'Draft' && planner['stale'] != true && blocks.isNotEmpty)
          FilledButton(onPressed: busy ? null : () => confirm('Approve calendar blocks?', blocks.map((b) => '${b['title']} · ${when(b['start'])}').join('\n'),
            () => post('/api/planner/${p['id']}/approve', {'sourceIds': blocks.map((b) => b['sourceId']).toSet().toList()})), child: const Text('Review and approve schedule')),
      ]]
    ];
  }
  int jobPage = 0;
  int workspacePage = 0;
  int planPage = 0;

  Widget picker(List<String> labels, int selected, ValueChanged<int> choose) =>
    Padding(padding:const EdgeInsets.only(bottom:12),child:Wrap(spacing:8,runSpacing:4,children:[
      for(var i=0;i<labels.length;i++) ChoiceChip(label:Text(labels[i]),selected:selected==i,
        showCheckmark:false,onSelected:(_)=>choose(i))
    ]));

  List<Widget> groups(List<Map<String,dynamic>> rows, String Function(Map<String,dynamic>) label,
      Widget Function(Map<String,dynamic>) render, String empty) {
    final buckets = <String,List<Map<String,dynamic>>>{};
    for(final row in rows) {
      final name = label(row).trim();
      (buckets[name.isEmpty ? 'Unclassified' : name] ??= []).add(row);
    }
    if(rows.isEmpty) return [card(empty,'')];
    return [for(final entry in buckets.entries)
      Card(child:ExpansionTile(key:ValueKey('$tab/$workspacePage/$jobPage/${entry.key}'),
        title:Text(entry.key,style:const TextStyle(fontWeight:FontWeight.bold)),
        trailing:badge(entry.value.length.toString()), initiallyExpanded:buckets.length==1,
        childrenPadding:const EdgeInsets.symmetric(horizontal:8),
        children:entry.value.map(render).toList()))];
  }

  String taskGroup(Map<String,dynamic> t) {
    if(t['done']==true) return 'Completed';
    final due = DateTime.tryParse(str(t['due']))?.toLocal();
    if(due==null) return 'No confirmed date';
    final now = DateTime.now();
    if(DateUtils.isSameDay(due,now)) return 'Due today';
    return due.isBefore(now) ? 'Overdue' : 'Upcoming';
  }

  String fileGroup(Map<String,dynamic> d) {
    final name = str(d['name']).toLowerCase();
    if(RegExp(r'cover[ _-]*letter').hasMatch(name)) return 'Cover letters';
    if(RegExp(r'r[eé]sum[eé]|(^|[^a-z])cv([^a-z]|$)').hasMatch(name)) return 'Résumés';
    if(name.contains('certificate')) return 'Certificates';
    return 'Other files';
  }

  Widget jobRecord(Map<String,dynamic> j) {
    final ids = j['documentIds'];
    final files = records(state['docs']).where((d)=>ids is List && ids.contains(d['id']));
    return card(str(j['title']),[j['company'],j['location']].map(str).where((s)=>s.isNotEmpty).join(' · '),
      extra:Column(crossAxisAlignment:CrossAxisAlignment.start,children:[
        if(str(j['deadline']).isNotEmpty) Text('Deadline · ${j['deadline']}'),
        if(str(j['notes']).isNotEmpty) Text(str(j['notes'])),
        for(final d in files) Text('Attached · ${d['name']}'),
        if(Uri.tryParse(str(j['url']))?.scheme=='https')
          TextButton(onPressed:()=>launchUrl(Uri.parse(str(j['url'])),mode:LaunchMode.externalApplication),child:const Text('Open listing'))
      ]));
  }

  List<Widget> jobsView() {
    final jobs = records(state['jobs']);
    final matches = recommendations.where((r)=>r['job'] is Map && r['job']['status']=='Discovered').toList();
    final tracked = jobs.where((j)=>!['Discovered','Skipped'].contains(j['status'])).toList();
    final skipped = jobs.where((j)=>j['status']=='Skipped').toList();
    return [
    picker(['Discover','Tracker (${tracked.length})','Skipped (${skipped.length})'],jobPage,(i)=>setState(()=>jobPage=i)),
    if(jobPage==1) ...[
      heading('Application tracker','Approved means ready to submit. Only mark a role applied after submission.'),
      ...groups(tracked,(j)=>str(j['status']),jobRecord,'No tracked applications')
    ] else if(jobPage==2) ...[
      if(skipped.isEmpty) card('No skipped roles',''),
      ...skipped.map(jobRecord)
    ] else ...[
    if (state['daily_discovery'] is Map)
      card('Daily shortlist · 10 AM IST', '${state['daily_discovery']['day']} · ${state['daily_discovery']['total_matches']} matching records. Portal imports and alerts only.'),
    FilledButton(onPressed: busy ? null : () => post('/api/discovery/run'), child: const Text('Refresh daily shortlist')),
    OutlinedButton(onPressed: busy ? null : () => post('/api/discovery/settings', {'enabled': state['discovery_enabled'] != true}), child: Text(state['discovery_enabled'] == true ? 'Disable daily shortlist' : 'Enable daily shortlist')),
    section('Ranked matches · ${matches.length}'),
    ...matches.map((r) {
      final j = r['job'] as Map;
      return card(str(j['title']), '${j['company']} · ${r['score']}% match',
        extra: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(str(j['description']), maxLines: 5, overflow: TextOverflow.ellipsis),
          if (Uri.tryParse(str(j['url']))?.scheme == 'https')
            OutlinedButton(onPressed: () async {
              if (!await launchUrl(Uri.parse(str(j['url'])), mode: LaunchMode.externalApplication) && mounted) {
                setState(() => error = 'Cannot open job link.');
              }
            }, child: const Text('Open job listing')),
          OutlinedButton(onPressed: busy ? null : () => confirm('Prepare application?', '${j['title']} at ${j['company']}',
            () => post('/api/proposals', {'kind': 'prepare_job', 'payload': {'job_id': j['id']}})), child: const Text('Propose application'))
        ]));
    }),
    ...groups(jobs.where((j)=>j['status']=='Discovered' && !matches.any((r)=>r['job']['id']==j['id'])).toList(),
      (j)=>'Other discovered roles',jobRecord,'No additional discoveries')
    ]
  ];
  }

  List<Widget> moreView() => [
    picker(['Tasks','Inbox','Documents','Decisions','Settings'],workspacePage,(i)=>setState(()=>workspacePage=i)),
    if(workspacePage==0) ...groups(records(state['tasks']),taskGroup,task,'No tasks yet'),
    if(workspacePage==1) ...groups(records(state['messages']),(m)=>m['securityFlag']==true ? 'Security review' : str(m['category']),
      (m)=>card(str(m['subject']),str(m['date'])),'No imported messages'),
    if(workspacePage==2) ...groups(records(state['docs']),fileGroup,
      (d)=>card(str(d['name']),d['size'] is num ? '${(d['size']/1024).ceil()} KB' : 'Private document'),'No documents'),
    if(workspacePage==3) ...groups(records(state['approvals']),(a)=>str(a['status']),approval,'No decisions'),
    if(workspacePage==4) ...[
    section('App updates'), card('Manning $_version', 'Open the private GitHub release page to check for newer signed builds.',
      extra: OutlinedButton(onPressed: () async {
        if (!await launchUrl(Uri.parse(_releases), mode: LaunchMode.externalApplication) && mounted) {
          setState(() => error = 'Cannot open the release page.');
        }
      }, child: const Text('Check releases'))),
    OutlinedButton(onPressed: busy ? null : () => run(() async {
      try { await api!.logout(); } finally { if (mounted) setState(() { api = null; state = {}; planner = {}; today = {}; recommendations = []; reply = ''; tab = 0; jobPage=0; planPage=0; workspacePage=0; }); }
    }), child: const Text('Sign out'))
    ]
  ];

  Widget metric(String name, Object value) => Expanded(child:Column(children:[
    Text('$value', style: TextStyle(color:Theme.of(context).colorScheme.primary,fontSize:25,fontWeight:FontWeight.bold)),
    Text(name,textAlign:TextAlign.center,style:const TextStyle(fontSize:13))
  ]));

  Widget badge(String status) {
    final color = switch(status.toLowerCase()) {
      'offer' => Colors.green, 'interview' => Colors.orange,
      'rejected' => Colors.red, _ => Colors.blue
    };
    return Container(padding: const EdgeInsets.symmetric(horizontal:12, vertical:5),
      decoration: BoxDecoration(color:color.withAlpha(35),borderRadius: BorderRadius.circular(10)),
      child:Text(status,style:TextStyle(fontWeight:FontWeight.w600,
        color:Theme.of(context).brightness == Brightness.dark ? color.shade200 : color.shade900)));
  }

  Widget shortcuts() {
    const icons = [Icons.auto_awesome, Icons.calendar_month, Icons.work, Icons.folder_open];
    const colors = [Color(0xffe0525a),Color(0xff93600b),Color(0xff00857c),Color(0xff5363bd)];
    return LayoutBuilder(builder:(context,box) {
      final cols = box.maxWidth < 320 || MediaQuery.textScalerOf(context).scale(14)>17 ? 2 : 4;
      return Wrap(spacing:8,runSpacing:8,children:List.generate(4,(i) =>
        SizedBox(width:(box.maxWidth-8*(cols-1))/cols,child:Material(
          color:Theme.of(context).colorScheme.surface,borderRadius:BorderRadius.circular(16),
          child:InkWell(borderRadius:BorderRadius.circular(16),onTap:()=>setState(()=>tab=i+1),
            child:Padding(padding:const EdgeInsets.symmetric(vertical:14),child:Column(children:[
              CircleAvatar(backgroundColor:colors[i].withAlpha(28),child:Icon(icons[i],
                color:Theme.of(context).brightness==Brightness.dark ? Colors.white : colors[i])),
              const SizedBox(height:8), Text(['Ask AI','Planner','Jobs','More'][i],textAlign:TextAlign.center,
                style:const TextStyle(fontSize:13,fontWeight:FontWeight.w600))
            ])))))));
    });
  }

  void searchWorkspace() {
    final items = <Widget Function()>[];
    final labels = <String>[];
    void add(String label, Widget Function() build) { labels.add(label.toLowerCase()); items.add(build); }
    for(final t in records(state['tasks'])) { add(str(t['title']),()=>card(str(t['title']), 'Task · ${str(t['due'])}')); }
    for(final j in records(state['jobs'])) { add('${j['title']} ${j['company']}',()=>card(str(j['title']),str(j['company']),extra:badge(str(j['status'])))); }
    for(final d in records(state['docs'])) { add(str(d['name']),()=>card(str(d['name']),'Document')); }
    var query = '';
    showModalBottomSheet<void>(context:context,isScrollControlled:true,useSafeArea:true,
      builder:(c)=>StatefulBuilder(builder:(c,update) {
        final matches = [for(var i=0;i<labels.length;i++) if(labels[i].contains(query)) i];
        return Padding(padding:EdgeInsets.fromLTRB(16,16,16,MediaQuery.viewInsetsOf(c).bottom),
          child:Column(children:[
            TextField(autofocus:true,onChanged:(v)=>update(()=>query=v.trim().toLowerCase()),
              decoration:InputDecoration(hintText:'Search workspace',prefixIcon:const Icon(Icons.search),
                suffixIcon:IconButton(icon:const Icon(Icons.close),onPressed:()=>Navigator.pop(c)))),
            const SizedBox(height:12),
            Expanded(child:matches.isEmpty ? const Center(child:Text('No results')) :
              ListView.builder(itemCount:matches.length,itemBuilder:(_,i)=>items[matches[i]]()))
          ]));
      }));
  }

  @override
  Widget build(BuildContext context) {
    final signedIn = api != null && state.isNotEmpty;
    return Scaffold(
      body: DecoratedBox(decoration:BoxDecoration(gradient:LinearGradient(begin:Alignment.topLeft,end:Alignment.bottomRight,colors:Theme.of(context).brightness==Brightness.dark ? const [Color(0xff1a1a2e),Color(0xff16213e)] : const [Color(0xfff2f4f7),Color(0xffd5dae0)])),child:SafeArea(child: ListView(key:ValueKey(signedIn ? tab : -1),children:[
        Container(padding:const EdgeInsets.fromLTRB(20,22,16,24),
          decoration:const BoxDecoration(gradient:LinearGradient(colors:[Color(0xff232349),Color(0xff5044ca),Color(0xff00c4db)],
            begin:Alignment.topLeft,end:Alignment.bottomRight,stops:[0,.75,1]),
            borderRadius:BorderRadius.vertical(bottom:Radius.circular(30))),
          child:Column(children:[
            Row(children:[
              Expanded(child:Column(crossAxisAlignment:CrossAxisAlignment.start,children:[
                const Text('Manning',style:TextStyle(color:Colors.white,fontWeight:FontWeight.w600,letterSpacing:1)),
                const SizedBox(height:4),
                Text(!signedIn ? 'Welcome back' : tab==0 ? (DateTime.now().hour<12 ? 'Good morning' : DateTime.now().hour<17 ? 'Good afternoon' : 'Good evening') : titles[tab],
                  style:const TextStyle(color:Colors.white,fontSize:26,fontWeight:FontWeight.bold))
              ])),
              if(signedIn) IconButton(onPressed:busy ? null : ()=>run(refresh),icon:const Icon(Icons.refresh,color:Colors.white),tooltip:'Refresh'),
              if(signedIn) IconButton(onPressed:()=>setState(() {tab=4; workspacePage=4;}),tooltip:'Workspace settings',
                icon:const CircleAvatar(backgroundColor:Colors.white,child:Icon(Icons.person_outline,color:Color(0xff5044ca))))
            ]),
            if(signedIn && tab==0) ...[
              const SizedBox(height:20),
              Material(color:Colors.white,borderRadius:BorderRadius.circular(15),child:InkWell(
                onTap:searchWorkspace,borderRadius:BorderRadius.circular(15),
                child:const Padding(padding:EdgeInsets.all(14),child:Row(children:[
                  Icon(Icons.search,color:Color(0xff526271)),SizedBox(width:10),
                  Expanded(child:Text('Search tasks, jobs and documents',style:TextStyle(color:Color(0xff526271))))
                ]))))
            ]
          ])),
        Padding(padding:const EdgeInsets.all(18),child:Column(crossAxisAlignment:CrossAxisAlignment.stretch,children:[
        if (busy) const LinearProgressIndicator(),
        if (error != null) Card(child: Padding(padding: const EdgeInsets.all(12), child: Text(error!, style: TextStyle(color: Theme.of(context).colorScheme.error)))),
        if (!signedIn) ...[
          heading('Your personal workspace', 'Sign in to sync your Android and desktop experience.'),
          ExpansionTile(tilePadding: EdgeInsets.zero,title: const Text('Server settings'),children:[TextField(controller: endpoint, keyboardType: TextInputType.url, decoration: const InputDecoration(labelText: 'Manning server (HTTPS)'))]),
          const SizedBox(height:12),
          TextField(controller: email, keyboardType: TextInputType.emailAddress, decoration: const InputDecoration(prefixIcon: Icon(Icons.mail_outline), labelText: 'Email')),
          const SizedBox(height:12),
          TextField(controller: password, obscureText: true, decoration: const InputDecoration(prefixIcon: Icon(Icons.lock_outline), labelText: 'Password')),
          const SizedBox(height: 18), FilledButton(onPressed: busy ? null : signIn, child: const Text('Sign in'))
        ] else ...(switch (tab) {0 => todayView(), 1 => assistantView(), 2 => plannerView(), 3 => jobsView(), _ => moreView()})
        ]))
      ]))),
      bottomNavigationBar: signedIn ? NavigationBar(animationDuration:const Duration(milliseconds:200),labelBehavior:NavigationDestinationLabelBehavior.onlyShowSelected,selectedIndex: tab, onDestinationSelected: (i) => setState(() => tab = i),
        destinations: List.generate(titles.length, (i) => NavigationDestination(
          icon: Icon([Icons.today_outlined, Icons.auto_awesome, Icons.calendar_month_outlined, Icons.work_outline, Icons.more_horiz][i]), label: titles[i]))) : null,
    );
  }
}
