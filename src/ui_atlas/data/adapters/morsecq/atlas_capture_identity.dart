import 'dart:io';

const atlasTheme = String.fromEnvironment(
  'MORSECQ_SHOT_THEME',
  defaultValue: 'light',
);

// Report the compile-time values from the target kernel.
Map<String, String> atlasCaptureIdentity(String kind) => {
  'attempt': const String.fromEnvironment('UI_ATLAS_MORSECQ_ATTEMPT'),
  'theme': atlasTheme,
  'platform': Platform.operatingSystem,
  'kind': kind,
};
