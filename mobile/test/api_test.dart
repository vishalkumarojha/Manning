import 'package:flutter_test/flutter_test.dart';
import 'package:manning/api.dart';

void main() {
  test('requires HTTPS and prevents embedded credentials', () {
    expect(() => ManningApi('http://example.com'), throwsA(isA<ApiException>()));
    expect(() => ManningApi('https://user:pass@example.com'), throwsA(isA<ApiException>()));
    expect(() => ManningApi('https://example.com/path'), throwsA(isA<ApiException>()));
  });
  test('allows a clean HTTPS origin and blocks non-API calls', () async {
    final api = ManningApi('https://example.com');
    expect(api.base.host, 'example.com');
    await expectLater(api.request('/private'), throwsA(isA<ApiException>()));
    api.close();
  });
}
