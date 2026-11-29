# Onimusha Lite Runtime v0.1.0

## 소스와 빌드

DroidDeck 0.7.11 태그는 `c6169cba808d82f4d247b00bf01827506c1db54d`입니다. 원본 빌드는 해당 커밋에서 `git submodule update --init --recursive` 후 README의 `bash tools/build_local.sh`를 사용합니다. 이 스크립트는 Docker 크로스 컴파일 및 런타임 구성요소 준비를 거쳐 Gradle 릴리스 APK를 만듭니다. Java 17 JDK, SDK 34, CMake 3.22.1과 `tools/ci/toolchains.env`의 NDK가 필요합니다. 호스트 도구와 크로스 컴파일러의 상세 목록은 [빌드 안내](../README.md#build)를 참조하세요.

OLR 소스는 이 저장소의 기존 main `a847ae5f39d9489fbd8cbeb3f6a2841c41819125`을 기준으로 합니다. DroidDeck은 GPL-3.0이며, 각 구성요소의 출처와 라이선스는 [README](../README.md#credits-and-licence)와 원본 [LICENSE](../LICENSE)에 있습니다.

PR의 **Build OLR APK** 실행이 성공하면 해당 실행의 **Artifacts**에서 `Onimusha-Lite-Runtime-v0.1.0` ZIP을 내려받습니다. ZIP에는 APK, 패키지 정보, 서명 검증 출력과 SHA-256 목록이 포함됩니다. 워크플로는 릴리스 게시 없이 테스트 서명 APK를 업로드합니다.

## 설치와 복원

| 항목 | 공식 DroidDeck 0.7.11 배포 APK | OLR 빌드 설정 |
| --- | --- | --- |
| Android 패키지 | `com.droiddeck.launcher` | `com.droiddeck.launcher.olr` |
| versionCode / versionName | `20 / 0.7.11` | `1 / 0.1.0` |
| 서명 인증서 SHA-256 | `b241ea7d77822d39b89d3227e06f3ecf62adec6cbfd38ad06196787991b5d3f0` | `a40da80a59d170caa950cf15c18c454d47a39b26989d8b640ecd745ba71bf5dc` |

공식 배포 APK는 `aapt dump badging`과 `apksigner verify --print-certs`로 확인했습니다. OLR 값은 Gradle 설정과 테스트 키에서 읽었습니다. Android는 별도 패키지에 별도 앱 데이터 디렉터리를 할당하므로 공존하는 구조입니다. 실제 기기의 동시 설치는 별도 확인이 필요합니다.

1. 공식 DroidDeck을 설치한 상태에서 OLR APK를 설치합니다. USB 디버깅을 사용하는 경우 `adb install Onimusha-Lite-Runtime-v0.1.0.apk`를 실행합니다.
2. OLR을 열고 런타임을 설치한 뒤 Steam에 직접 로그인합니다. 기존 드라이버 ZIP은 OLR의 드라이버 가져오기에서 별도로 선택합니다.
3. Bionic을 시험하려면 **Run without proot**을 활성화한 뒤, Steam 세션을 종료하고 **Components → Experimental builds → Install from file**에서 DroidDeck-Bionic ARM64 아카이브를 선택합니다. 설치한 로컬 빌드는 Bionic 항목 및 게임별 Proton 선택에 나타납니다.
4. 공식 환경으로 돌아가려면 OLR 세션을 종료하고 공식 DroidDeck을 실행합니다. 두 앱의 앱 전용 데이터와 계정은 별도입니다. OLR 로그나 로컬 세이브가 필요하면 OLR을 제거하기 전에 Steam Cloud 동기화와 내보내기 상태를 확인합니다.

기존 설치가 Android 앱 전용 경로에 있으면 OLR에서 바로 접근할 수 없습니다. 두 앱이 접근할 수 있는 공유 폴더에 기존 Steam 라이브러리가 있는 경우에는 기존 **Steam Libraries** 폴더 등록 경로로 해당 라이브러리를 찾을 수 있습니다. 먼저 Steam Storage 화면에서 인식을 확인하고 한 번에 한 클라이언트만 사용하세요. Steam은 앱 매니페스트와 게임 파일을 업데이트할 수 있습니다. 보조 라이브러리의 앱별 `compatdata`·`shadercache` 분리는 [SecondaryLibrary](../app/src/main/java/com/droiddeck/launcher/session/SecondaryLibrary.kt) 구현을 따릅니다. 공식 앱 전용 파일의 자동 이전은 제공하지 않습니다.

## 경량 세션과 메모리 비교

Steam 로그인 및 설치를 마친 후 Steam 세션을 종료합니다. OLR 라이브러리에서 **Onimusha: Way of the Sword**를 직접 시작하면 새 Steam 세션 시작 시 로컬 Steam 메타데이터의 게임 제목을 확인합니다. 이미 실행 중인 Steam 세션 안에서 시작하는 경우 해당 세션의 기존 구성으로 실행됩니다.

경량 세션의 Gamescope 게임 표면은 960×540입니다. 세션에서 `VKD3D_CONFIG=nodxr`를 설정하고, 호환성 때문에 강제되는 드라이버를 제외하면 Turnip sysmem 설정을 적용하지 않습니다. Steam 인증 및 WebHelper를 유지하면서 CEF의 GPU 합성을 끕니다. 런처 이미지의 메모리 캐시를 비우고, 세션용 스토어 요청 감시·Epic 준비·Steam 캡처 인코더·Decky·프레임 생성·Gamescope HDR 시작을 생략합니다. Proton 11-14.1, VKD3D 3.2.0과 DD-Turnip-Onimusha 선택은 설치된 사용자 구성에 따릅니다.

세션 로그 디렉터리의 `olr-memory.tsv`는 약 5초마다 RAM 가용량, 스왑 사용량, 직전 표본 대비 변화, 읽을 수 있는 커널 메모리 PSI 및 KGSL GPU 할당량을 기록합니다. Steam, WebHelper, Wine, FEX, Gamescope와 런처는 접근 가능한 자식 PID를 이름과 Wine 환경으로 분류합니다. 수치는 익명·공유 메모리 RSS 합계입니다. 공유 페이지는 중복 집계될 수 있고, 이름이 바뀐 FEX/Wine 실행은 다른 그룹으로 나타날 수 있습니다. KGSL 값은 기기 전체이며 누락된 수치는 빈 칸입니다. `events.jsonl`에는 경량 세션의 게스트 시작 전 또는 이미 실행 중인 Steam에 게임 실행을 요청하는 시점의 가용 RAM이 기록됩니다.

동일한 게임 빌드, 드라이버, Proton, RAM Plus 상태에서 로고, 언어 선택, 초기 설정 저장, 메뉴 진입 도달 시점을 앱 로그와 맞춰 비교하세요. 기존 Memory HUD, 세션 종료 로그 수집과 suspend/zram 정책은 유지합니다.

`POSIX_FADV_DONTNEED`는 파일 디스크립터로 접근 가능한 범위의 페이지 캐시에 대한 힌트입니다. Wine의 익명 메모리와 GPU 할당량에는 적용되지 않으며, 게임이 곧 다시 읽는 파일을 회수하면 로딩 중 I/O가 늘어날 수 있습니다. Galaxy S24 Ultra에서 대상 파일과 로딩 영향을 검증하기 전까지 이 기능은 구현 범위에서 제외했습니다.
