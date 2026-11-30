# Onimusha Lite Runtime v0.2.0

OLR v0.1.0 커밋 `9139fe1f2f77624afcbdb298e5b79381409bb8cd`에서 분기했습니다. DroidDeck 0.7.11의 Steam 클라이언트, 라이선스·Steam Cloud 경로, Proton·FEX·VKD3D·Turnip 선택, Bionic·Glibc, Gamescope zero-copy 설정을 사용합니다.

## 메모리 옵션

**Setup → Android memory → Steam runtime profile**에서 프리셋을 선택한 뒤 개별 설정을 바꿀 수 있습니다. 프리셋을 다시 선택하면 해당 기본값을 불러옵니다. 새 설치는 Standard이며 v0.1.0에서 이미 저장한 개별 토글은 그대로 읽습니다.

| 프리셋 | 기능 |
| --- | --- |
| Standard | 기존 세션 동작과 v0.1.0 측정 방식 |
| Lite | v0.1.0의 Steam CEF 소프트웨어 합성, Steam 게임 시작 전 Coil 메모리 캐시 비우기, Steam 세션 시작 시 Decky 시작과 Epic 라이브러리 동기화 생략 |
| Ultra Lite | Lite 기능, 12GB급 기기용 메모리 압박 대응, 실험적 파일 캐시 요청, 압박 시 세부 측정 가속 |

HDR·프레임 생성·화면 후처리를 끄는 옵션은 별도이며 세 프리셋에서 기본 OFF입니다. Steam 로그인을 포함한 브라우저 UI가 유지됩니다. CEF 설정은 v0.1.0의 두 인자를 사용합니다. 소프트웨어 합성은 GPU 사용량이 줄더라도 CPU PSS가 늘 수 있습니다. Decky와 자발적 Epic 시작 동기화 생략은 세션 시작 시 결정됩니다. 사용자가 요청한 스토어 실행 서비스나 로그인·동기화 작업을 강제 종료하지 않습니다. 옵션을 끄고 새 세션을 시작하면 기존 시작 경로를 복원합니다.

가용 RAM이 1152 MiB 이하이거나 1536 MiB 이하에서 직전 표본 대비 128 MiB 이상 줄 때 대응합니다. 1792 MiB 이하에서는 PSI some avg10이 5% 이상이고 가용 RAM이 128 MiB 이상 또는 SwapFree가 64 MiB 이상 감소한 경우에도 대응합니다. 기존 일시정지/zram 정책과 Android LMKD 설정은 그대로입니다. 빠른 측정은 6초 간격을 목표 2초로 줄이고, 상세 PSS 조회에 약 100 ms의 작업 예산을 적용합니다. 개별 커널 읽기가 해당 예산을 초과할 수 있어 느린 표본 다음에는 6초 간격으로 돌아갑니다. `olr-memory-v2.tsv`의 열과 결측 처리 방식은 유지합니다.

파일 캐시 요청 한도는 64/128/256/512 MiB입니다. 세션당 한 번의 제한된 스캔에서 앱 전용 Coil 이미지 데이터 파일만 대상으로 하며 개별 파일은 최대 16 MiB입니다. 게임 데이터, 로그인, 라이브러리 및 셰이더 경로는 대상에서 제외했습니다. 로그의 성공 요청 바이트는 커널이 실제로 회수한 바이트와 별개입니다. 대상을 확대할 때는 게임 로딩 I/O와 경합할 수 있어 이번 버전에서 다른 디렉터리를 포함하지 않았습니다.

실기 비교는 동일한 게임·Steam 상태, 해상도, 드라이버, RAM Plus, Proton과 캐시 상태에서 Standard, 각 토글 단독, Lite, Ultra Lite 순으로 측정합니다. `MemAvailable`, PSI, KGSL, Steam/WebHelper PSS·SwapPss와 샘플 수, 로딩 시간을 기록합니다. KGSL은 기기 총량입니다. GPU 급증을 개별 Vulkan 이미지 또는 스왑체인에 귀속할 수 있는 트레이스가 아직 없습니다. 500–1024 MiB는 검증 목표입니다.

## Release 서명 준비

저장소 소유자가 신뢰할 수 있는 로컬 컴퓨터에서 키를 생성하고 백업합니다. 키와 비밀번호는 비밀번호 관리자 또는 암호화된 백업에 보관합니다.

```bash
umask 077
keytool -genkeypair -storetype PKCS12 -keystore olr-release.p12 -alias olr-release \
  -keyalg RSA -keysize 3072 -validity 10000 -dname 'CN=Onimusha Lite Runtime Release'
keytool -exportcert -storetype PKCS12 -keystore olr-release.p12 -alias olr-release |
  openssl dgst -sha256
```

1. GitHub 저장소 **Settings → Environments**에서 `olr-release` 환경을 생성하고 배포 브랜치를 `olr-v0.2.0`으로 제한합니다.
2. 이 환경의 Secrets에 `OLR_KEYSTORE_BASE64`와 `OLR_KEYSTORE_PASSWORD`를 등록합니다. 전자는 `openssl base64 -A -in olr-release.p12`로 얻는 한 줄의 PKCS12 인코딩입니다. PKCS12에는 동일한 키·저장소 비밀번호를 사용합니다.
3. 저장소 **Settings → Secrets and variables → Actions → Variables**에 공개 인증서의 64자리 16진수 SHA-256을 `OLR_RELEASE_CERT_SHA256`으로 등록합니다. 이 값은 APK 검사와 앱의 업데이트 인증서 핀에 쓰입니다.
4. **Build OLR APK**를 `olr-v0.2.0`에서 새로 실행합니다. 서명 작업은 빌드와 테스트가 끝난 동일 실행의 APK를 사용합니다. 환경 Secrets는 PR 빌드에 제공되지 않습니다.

서명 작업은 오프라인 키를 일시 파일에만 기록하고 서명 직후 제거합니다. APK 서명 v2·v3, 16 KiB 정렬, RSA 키 크기, 패키지 ID, 버전, ARM64 및 실제 서명 인증서 지문을 확인합니다. 공개 테스트 키는 Debug 경로에 남아 있고 Release에는 사용되지 않습니다. 서명 키 변경이 삼성의 경고를 해소하는지는 기기에서 확인해야 합니다.

## 보안 검토 및 설치

- 패키지와 권한 목록은 최종 APK를 읽어 기록합니다. Android 30 이상에서 구형 쓰기 권한을, Android 33 이상에서 구형 읽기 권한을 요청하지 않습니다. All files는 기존 공유 라이브러리, Wi‑Fi 권한은 명시적 Wi‑Fi 검색, 마이크·카메라·Bluetooth·오버레이 및 설치 권한은 해당 기존 기능을 지원합니다. 소스 Manifest에 새 권한이나 외부 공개 컴포넌트를 추가하지 않았습니다.
- 기존 CI의 구성요소 체크섬과 런타임 입력 검증, ELF 검사에 더해 패키지된 라이브러리·asset별 SHA-256을 제공합니다. 이 목록은 결과물 식별용입니다. 런타임에서 별도로 다운로드되는 모든 타사 구성요소를 재검증했다는 뜻은 아닙니다. 새 의존성은 APK에 포함하지 않습니다.
- CI는 다이제스트로 고정한 ClamAV 이미지로 서명 전 APK를 스캔합니다. 이미지에 포함된 일일 서명 DB가 7일보다 오래되면 검사를 중단합니다. 이후 빌드에서 만료된 경우 검증된 최신 공식 ClamAV 이미지로 CI의 다이제스트를 갱신합니다. 검사에 실패하면 최종 APK Artifact의 업로드가 중단됩니다. 이 결과는 해당 엔진·DB가 보고한 범위입니다.

서명된 APK만 설치합니다. `olr-unsigned-signing-input`은 CI 서명 입력입니다. 설치된 정식 OLR은 같은 인증서를 사용한 후속 버전으로 데이터를 유지하며 업데이트할 수 있습니다. v0.1.0 테스트 키는 전용 릴리스 키와 다르므로 두 버전 사이의 덮어쓰기는 지원되지 않습니다. v0.2.0 설치 후에는 Standard를 선택해 런타임 옵션만 되돌릴 수 있습니다. 공식 DroidDeck이나 기존 공유 게임 파일을 삭제할 필요가 없습니다.
