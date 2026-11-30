# Onimusha Lite Runtime v0.1.0

## 소스와 빌드

DroidDeck 0.7.11 태그는 `c6169cba808d82f4d247b00bf01827506c1db54d`입니다. 원본 빌드는 해당 커밋에서 `git submodule update --init --recursive` 후 README의 `bash tools/build_local.sh`를 사용합니다. 이 스크립트는 Docker 크로스 컴파일 및 런타임 구성요소 준비를 거쳐 Gradle 릴리스 APK를 만듭니다. Java 17 JDK, SDK 34, CMake 3.22.1과 `tools/ci/toolchains.env`의 NDK가 필요합니다. 호스트 도구와 크로스 컴파일러의 상세 목록은 [빌드 안내](../README.md#build)를 참조하세요.

OLR APK 빌드는 공식 0.7.11 태그에서 분기한 `olr-v0.1.0-droiddeck-0.7.11`의 소스를 사용합니다. DroidDeck은 GPL-3.0이며, 각 구성요소의 출처와 라이선스는 [README](../README.md#credits-and-licence)와 원본 [LICENSE](../LICENSE)에 있습니다.

PR 또는 `olr-v0.1.0-droiddeck-0.7.11` 브랜치 푸시의 **Build OLR APK** 실행이 성공하면 해당 실행의 **Artifacts**에서 `Onimusha-Lite-Runtime-v0.1.0` ZIP을 내려받습니다. ZIP에는 APK, 패키지 정보, 서명 검증 출력과 SHA-256 목록이 포함됩니다. 워크플로는 릴리스 게시 없이 테스트 서명 APK를 업로드합니다.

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

## 메모리 옵션과 롤백

**Setup → Android memory**에서 옵션을 각각 켜고 새 Steam 세션을 시작합니다. 세 옵션의 기본값은 OFF입니다. OFF로 되돌리고 Steam 세션을 재시작하면 기존 동작을 복원합니다. Steam 클라이언트와 WebHelper를 유지하며 Gamescope zero-copy, 해상도, HDR, 프레임 생성, Turnip sysmem과 드라이버는 기존 선택을 따릅니다.

| 옵션 | 활성 상태에서 달라지는 동작 |
| --- | --- |
| Steam software web compositing | 기존 Steam 시작 경로에서 CEF GPU 렌더링과 합성을 끕니다. CPU 메모리로 비용이 이동할 수 있으므로 GPU와 WebHelper PSS를 같이 비교합니다. |
| Aggressive Low Memory Mode (12 GB) | 커널 `MemTotal`이 10–13 GiB인 기기에서 가용 RAM을 약 2초 간격으로 봅니다. 가용 RAM이 1152 MiB 이하이거나, 1536 MiB 이하에서 직전 샘플 대비 128 MiB 이상 줄면 런처 이미지 메모리 캐시를 비웁니다. 재실행 간격은 최소 60초입니다. |
| Experimental image file cache advice | 동일한 압박 기준으로 세션당 한 번, 앱 전용 이미지 디스크 캐시의 데이터 파일에 `POSIX_FADV_DONTNEED`를 요청합니다. 읽기 전용 FD를 사용하고, 심볼릭 링크·하드링크·일반 파일 외 항목을 제외합니다. 개별 파일 16 MiB, 세션 전체 64 MiB로 범위를 제한합니다. |

기존 DroidDeck의 **Clear cached apps**와 **Background app limit**는 사용자가 켰을 때 시작 시 Android 백그라운드 앱에 적용됩니다. `SessionSuspendController`의 zram page-out은 세션 일시정지 시 동작하며, 재개 시 스왑을 다시 읽기 전에 현재 가용 RAM과 예상 복귀 후 여유를 검사합니다. 기존 정책은 유지하고 새 회수는 일시정지 중과 종료 요청 후에는 건너뜁니다. 커널에 성공한 파일 캐시 요청 바이트와 런처 이미지 캐시 바이트는 `app.log`에서 별도 항목으로 기록합니다. 실제 회수량은 요청 성공 바이트로 계산할 수 없습니다.

## 실측과 비교 방법

`olr-memory-v2.tsv`는 약 6초 간격으로 시스템 RAM·스왑·파일 캐시·PSI, KGSL의 기기 전체 GPU 할당량과 직전 표본 대비 변화, 프로세스 그룹별 RSS·PSS·SwapPss를 기록합니다. PSS의 anon/file/shmem 분류가 제공되는 기기에서는 해당 필드도 기록합니다. 값마다 관측 PID 수를 남기며, `smaps_rollup`을 읽지 못한 프로세스는 가능한 경우 `status`의 RSS만 포함합니다. 미관측 값은 빈 칸이며 시스템 총량, RSS, PSS, SwapPss, KGSL은 서로 합산하지 않습니다. 프로세스 그룹은 Android에서 보이는 자식 PID와 이름을 기반으로 하므로 이름이 바뀐 FEX 실행이나 목록에서 벗어난 PID는 일부 빠질 수 있습니다.

관측된 종료 직전 가용 RAM은 895 MB, 스왑 사용량은 7726 MB, RAM 사용률은 91.9%였습니다. GPU 값은 3905 MB로, 직전 10초 동안 약 930 MB 늘었습니다. 앱 보고값 162 MB만으로 전체 프로세스 PSS나 이 GPU 증가분을 설명할 수 없습니다. KGSL 총량으로는 증가 원인을 Vulkan 이미지, 셰이더 컴파일 또는 특정 프로세스에 귀속할 수 없습니다. FEX JIT와 Wine 힙도 anon PSS만으로 각각의 바이트를 분리할 수 없습니다.

1. 같은 Steam 빌드·저장 지점·드라이버·해상도·RAM Plus에서 모든 옵션을 끈 기준 실행을 기록합니다. 기존 셰이더 캐시를 유지하고 실행별 캐시 상태를 기록합니다.
2. 옵션을 한 번에 하나씩 바꾸고 캡콤 로고, 언어 선택, 초기 설정 저장, 메뉴 진입 시점을 `events.jsonl` 및 `session.log`와 맞춥니다. 파일 캐시 비교에는 로딩 시간과 시스템 `Cached`도 포함합니다.
3. 동일 조건에서 Glibc와 Bionic을 번갈아 선택하고 빌드 식별자를 기록합니다. Wine/FEX PSS 변화를 먼저 비교하고, JIT·힙 귀속은 기기에서 접근 가능한 매핑 정보 또는 구성요소 자체 통계로 확인합니다.
4. GPU 급증 구간은 기기 전체 KGSL 추세를 먼저 재현합니다. 기기가 제공하는 경우 프로세스별 GPU 카운터와 Vulkan 리소스 생성·해제 시점을 비교합니다. 프로파일링 결과가 나오기 전까지 그래픽 드라이버 선택과 zero-copy 동작을 그대로 둡니다.

클라우드 Linux의 비루팅 UID 1000에서 8 MiB 시험 파일에 동일한 네이티브 함수를 적용했습니다. `mincore` 상주 페이지가 2048개에서 0개로 줄었고 파일 SHA-256은 동일했습니다. 이 결과는 호스트의 파일 페이지 캐시에 대한 검증입니다. Galaxy S24 Ultra에서의 커널 동작, 프로세스 메모리와 로딩 영향은 기기에서 검증해야 합니다.
