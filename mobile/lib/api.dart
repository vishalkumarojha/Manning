import 'dart:convert';
import 'dart:io';

class ApiException implements Exception {
  final String message;
  final int status;
  const ApiException(this.message, [this.status = 0]);
  @override
  String toString() => message;
}

class ManningApi {
  final Uri base;
  final HttpClient _client = HttpClient()..connectionTimeout = const Duration(seconds: 15);
  final Map<String, Cookie> _session = {};
  ManningApi(String endpoint) : base = Uri.parse(endpoint) {
    if (base.scheme != 'https' || base.host.isEmpty || base.userInfo.isNotEmpty ||
        base.hasQuery || base.hasFragment || (base.path.isNotEmpty && base.path != '/')) {
      throw const ApiException('Use the HTTPS origin of your Manning server.');
    }
  }

  // Session cookies stay in memory. No credentials or tokens are written to disk.
  Future<dynamic> request(String path, {String method = 'GET', Object? body, bool retry = true}) async {
    if (!path.startsWith('/api/') || path.contains('..')) {
      throw const ApiException('Invalid API route.');
    }
    final req = await _client.openUrl(method, base.resolve(path));
    req.followRedirects = false;
    req.headers.set(HttpHeaders.acceptHeader, 'application/json');
    for (final cookie in _session.values) {
      if (cookie.name != 'manning_refresh' || path.startsWith('/api/auth/')) {
        req.cookies.add(cookie);
      }
    }
    if (body != null) {
      req.headers.contentType = ContentType.json;
      req.write(jsonEncode(body));
    }
    final res = await req.close().timeout(const Duration(seconds: 40));
    for (final cookie in res.cookies) {
      if (cookie.name == 'manning_access' || cookie.name == 'manning_refresh') {
        if (cookie.maxAge == 0 || cookie.value.isEmpty) {
          _session.remove(cookie.name);
        } else {
          _session[cookie.name] = cookie;
        }
      }
    }
    final raw = await res.transform(utf8.decoder).join();
    if (res.statusCode == 401 && retry && !path.startsWith('/api/auth/') &&
        _session.containsKey('manning_refresh')) {
      await request('/api/auth/refresh', method: 'POST', retry: false);
      return request(path, method: method, body: body, retry: false);
    }
    dynamic value;
    try { value = jsonDecode(raw); } catch (_) { value = null; }
    if (res.statusCode < 200 || res.statusCode >= 300) {
      throw ApiException(value is Map && value['detail'] is String
          ? value['detail'] as String : 'Server request failed (${res.statusCode}).', res.statusCode);
    }
    if (value == null) throw const ApiException('Server did not return JSON.');
    return value;
  }

  Future<void> login(String email, String password) async {
    final health = await request('/api/health');
    if (health is! Map || health['status'] != 'ok' || health['mode'] != 'cloud') {
      throw const ApiException('Cloud workspace is not configured. Connect Supabase first.');
    }
    await request('/api/auth/login', method: 'POST', body: {'email': email, 'password': password});
  }
  Future<void> logout() async {
    try { await request('/api/auth/logout', method: 'POST'); }
    finally { _session.clear(); _client.close(force: true); }
  }
  void close() { _session.clear(); _client.close(force: true); }
}
