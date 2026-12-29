import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';
import 'api.dart';

void main() => runApp(const ManningApp());
const _endpoint = String.fromEnvironment('MANNING_API_URL', defaultValue: 'https://personalized-manning.vercel.app');
const _releases = 'https://github.com/vishalkumarojha/Manning/releases/latest';
const _version = String.fromEnvironment('MANNING_VERSION', defaultValue: '0.4.1');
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
    theme: ThemeData(useMaterial3: true, colorSchemeSeed: const Color(0xff326553),
      brightness: Brightness.light, scaffoldBackgroundColor: const Color(0xfff5f7f4)),
    darkTheme: ThemeData(useMaterial3: true, colorSchemeSeed: const Color(0xff326553),
      brightness: Brightness.dark),
    home: const Workspace(),
  );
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
    elevation: 0, margin: const EdgeInsets.only(bottom: 10),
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
    heading('Your day', 'Tasks, appointments and decisions in one place.'),
    card('Pending approvals', str(today['pending'] ?? 0), trailing: const Icon(Icons.fact_check_outlined)),
    section('Tasks'), if (records(today['tasks']).isEmpty) const Text('No open tasks.'),
    ...records(today['tasks']).map(task),
    section('Upcoming appointments'), ...records(today['events']).map(event),
    section('Review queue'), ...records(state['approvals']).where((a) => a['status'] == 'Pending').map(approval)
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
      ]
    ];
  }
  List<Widget> jobsView() => [
    heading('Opportunities', 'Personalized matches and application history.'),
    if (state['daily_discovery'] is Map)
      card('Daily shortlist · 10 AM IST', '${state['daily_discovery']['day']} · ${state['daily_discovery']['total_matches']} matching records. Portal imports and alerts only.'),
    FilledButton(onPressed: busy ? null : () => post('/api/discovery/run'), child: const Text('Refresh daily shortlist')),
    OutlinedButton(onPressed: busy ? null : () => post('/api/discovery/settings', {'enabled': state['discovery_enabled'] != true}), child: Text(state['discovery_enabled'] == true ? 'Disable daily shortlist' : 'Enable daily shortlist')),
    ...recommendations.map((r) {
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
    section('Application history'), ...records(state['jobs']).map((j) => card(str(j['title']), '${j['company']} · ${j['status']}'))
  ];
  List<Widget> moreView() => [
    heading('Workspace', 'Your connected information and app settings.'),
    section('All tasks'), ...records(state['tasks']).map(task),
    section('Smart inbox'), ...records(state['messages']).map((m) => card(str(m['subject']), '${m['category']} · ${m['date']}')),
    section('Documents'), ...records(state['docs']).map((d) => card(str(d['name']), 'Private document')),
    section('App updates'), card('Manning $_version', 'Open the private GitHub release page to check for newer signed builds.',
      extra: OutlinedButton(onPressed: () async {
        if (!await launchUrl(Uri.parse(_releases), mode: LaunchMode.externalApplication) && mounted) {
          setState(() => error = 'Cannot open the release page.');
        }
      }, child: const Text('Check releases'))),
    OutlinedButton(onPressed: busy ? null : () => run(() async {
      try { await api!.logout(); } finally { if (mounted) setState(() { api = null; state = {}; planner = {}; today = {}; recommendations = []; reply = ''; tab = 0; }); }
    }), child: const Text('Sign out'))
  ];

  @override
  Widget build(BuildContext context) {
    final signedIn = api != null && state.isNotEmpty;
    return Scaffold(
      appBar: AppBar(title: const Text('Manning'), actions: [
        if (signedIn) IconButton(onPressed: busy ? null : () => run(refresh), icon: const Icon(Icons.refresh), tooltip: 'Refresh')
      ]),
      body: SafeArea(child: ListView(padding: const EdgeInsets.all(20), children: [
        if (busy) const LinearProgressIndicator(),
        if (error != null) Card(child: Padding(padding: const EdgeInsets.all(12), child: Text(error!, style: TextStyle(color: Theme.of(context).colorScheme.error)))),
        if (!signedIn) ...[
          heading('Your personal workspace', 'Sign in to sync your Android and desktop experience.'),
          TextField(controller: endpoint, keyboardType: TextInputType.url, decoration: const InputDecoration(labelText: 'Manning server (HTTPS)')),
          TextField(controller: email, keyboardType: TextInputType.emailAddress, decoration: const InputDecoration(labelText: 'Email')),
          TextField(controller: password, obscureText: true, decoration: const InputDecoration(labelText: 'Password')),
          const SizedBox(height: 18), FilledButton(onPressed: busy ? null : signIn, child: const Text('Sign in'))
        ] else ...(switch (tab) {0 => todayView(), 1 => assistantView(), 2 => plannerView(), 3 => jobsView(), _ => moreView()})
      ])),
      bottomNavigationBar: signedIn ? NavigationBar(selectedIndex: tab, onDestinationSelected: (i) => setState(() => tab = i),
        destinations: List.generate(titles.length, (i) => NavigationDestination(
          icon: Icon([Icons.today_outlined, Icons.auto_awesome, Icons.calendar_month_outlined, Icons.work_outline, Icons.more_horiz][i]), label: titles[i]))) : null,
    );
  }
}
