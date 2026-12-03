# Toxee adapter

The standard debug build follows Toxee’s usual Flutter entry point. The adapter uses the app’s Flutter Skill and L3 extensions for keyed input and state assertions. Seeded conversations, friends and pending requests reuse the repository’s product screenshot fixture.

The backup pilot registers a fresh identity, cancels the actual system save UI, reopens it, and checks the filesystem before recording a successful write. A file in the Downloads staging area cannot satisfy the selected-destination assertion. On iOS, the adapter saves to a separate folder inside the test app’s Files area. On macOS it first tests a folder outside the test sandbox and captures a confirmed app error if writing there fails. It then retries inside the app’s dedicated test container. Temporary .tox bytes stay in test resources or in memory for restore verification.

The fixture builds for nearby privacy and call UI use separate kernels. Each result records the fixture source and kernel hashes. The nearby location and transport are synthetic. The call fixture does not use a live peer or a microphone. Screenshots of a system picker or save sheet retain their native layer classification.

The startup fixture builds run the normal bootstrap against a malformed account-deletion journal or a higher preferences schema. The adapter checks that startup blocks account access and preserves the isolated data. It captures the download fallback using a controlled launcher response. The iOS marker is written after installation to the run-owned simulator container. The macOS fixture requires the unique debug application sandbox.

The legacy ZIP flow puts the encrypted synthetic profile from the backup pilot inside a second encrypted envelope using the pinned app’s archive code. It feeds the ZIP to the existing test file picker seam and verifies both password prompts, account review and duplicate detection through the signed-out UI. App data and the verifier keys associated with this generated identity are cleaned after capture.

The group fixture creates an invitation-only group and uses a fixed location. It verifies queued records against the active group and takes separate images of the confirmation, pending messages, and reply composer. These receipts cover the local queue and the UI around it.

The `toxee-nearby-share-id` scene checks that no private send is attempted before consent. After confirmation it captures the queue feedback, then waits for that feedback to dismiss and captures the disabled waiting-for-reply row. The encrypted greeting is verified on the controlled in-memory transport.

The `toxee-chat-location-message` and `toxee-group-member-map` scenes use a private fixture account and the normal chat history ingestion path. The driver opens the single-chat location card, checks the Apple Maps disclosure and cancels it. It opens the group map from the real chat header and captures the visible marker names, the selected member's historical location and map action without scrolling, and the list. Only the group roster loader supplies fixture members. The scenes use synthetic historical coordinates and cover no live sharing, GPS access or external map launch.

The attachment route selects a dedicated text file in the system picker, then checks the local pending row and the missing-copy recovery action. The macOS chooser evidence keeps the document list and actions at original resolution, outside the host Finder sidebar. A pending row carries no remote receipt assertion. Flutter-only draft captures are listed separately from screenshots that visibly contain the iOS software keyboard.

Run-owned devices and a logged-in macOS desktop are required for the native steps. The process launching the adapter needs Accessibility and Screen Recording permissions for automation directed at the owned test windows. macOS builds use a unique debug bundle identifier and Xcode’s selected macOS SDK. The adapter skips any simulator containing an existing Toxee installation.
