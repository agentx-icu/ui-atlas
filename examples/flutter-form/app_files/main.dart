import 'package:flutter/material.dart';

final frameBoundary = GlobalKey();

void main() {
  runApp(RepaintBoundary(
    key: frameBoundary,
    child: MaterialApp(
      title: '设备登记',
      theme: ThemeData(colorSchemeSeed: const Color(0xff316b82)),
      home: const Registration(),
    ),
  ));
}

class Registration extends StatefulWidget {
  const Registration({super.key});

  @override
  State<Registration> createState() => _RegistrationState();
}

class _RegistrationState extends State<Registration> {
  final form = GlobalKey<FormState>();
  final name = TextEditingController();
  String? registered;

  @override
  void dispose() {
    name.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('设备登记')),
      body: Center(child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 440),
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: registered == null
              ? Form(
                  key: form,
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      const Text('填写一个名称，方便以后识别这台设备。'),
                      const SizedBox(height: 16),
                      TextFormField(
                        key: const Key('device-name'),
                        controller: name,
                        decoration: const InputDecoration(labelText: '设备名称', border: OutlineInputBorder()),
                        validator: (value) => value == null || value.trim().isEmpty ? '请输入设备名称' : null,
                      ),
                      const SizedBox(height: 16),
                      FilledButton(
                        onPressed: () {
                          if (!form.currentState!.validate()) return;
                          setState(() => registered = name.text.trim());
                        },
                        child: const Text('登记'),
                      ),
                    ],
                  ),
                )
              : Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Text('已登记：$registered'),
                    TextButton(
                      onPressed: () => setState(() {
                        name.clear();
                        registered = null;
                      }),
                      child: const Text('登记另一台设备'),
                    ),
                  ],
                ),
        ),
      )),
    );
  }
}
