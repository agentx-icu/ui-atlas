import 'package:integration_test/integration_test.dart';

import 'atlas_catalog_end.dart';
import 'atlas_catalog_extra.dart';
import 'atlas_catalog_last.dart';
import 'atlas_catalog_learn.dart';
import 'atlas_catalog_quick.dart';
import 'atlas_catalog_support.dart';

void main() {
  final catalog = AtlasCatalog(
    IntegrationTestWidgetsFlutterBinding.ensureInitialized(),
  );
  registerQuick(catalog);
  registerLearn(catalog);
  registerExtra(catalog);
  registerEnd(catalog);
  registerLast(catalog);
}
