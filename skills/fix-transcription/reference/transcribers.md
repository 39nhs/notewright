# 채보 모델 설치 (선택)

**필요할 때만** 쓰는 외부 모델의 설치 안내다. 화음처럼 음을 가르기 어려울 때 기준점으로 삼는다. notewright에 들어 있지
않으며 없어도 작업할 수 있다.

Claude는 아래에서 도구와 사양을 고르고, 맞는 명령과 다운로드 용량을 사용자에게 알린 뒤 동의를 받고 설치한다.
Hugging Face 로그인과 라이선스 동의는 사용자가 직접 한다. 토큰을 대화에 붙여 넣게 하지 않는다.

## 1. 고르기

| 녹음 | 도구 | 나오는 것 |
|---|---|---|
| 피아노 독주 | **Transkun** | 음, 세기, 페달 |
| 여러 악기 | **muScriptor `small`** | 악기별 음. 세기와 페달은 나오지 않는다 |

기준점으로는 muScriptor `small`(모델 0.4 GB)이면 된다. `medium`(1.2 GB)과 `large`(5.5 GB)는 사용자가 원할 때만 쓴다.

## 2. 사양에 맞추기

| PC | `--torch-backend` | Windows 다운로드 |
|---|---|---|
| **기본** (그래픽카드와 무관) | `cpu` | 약 0.13 GB |
| 긴 구간을 자주 돌리고 GTX 16·RTX 20 시리즈 이후 | `cu128` | 약 2.7 GB |
| 긴 구간을 자주 돌리고 GTX 900·10 시리즈 | `cu126` | 약 2.6 GB |
| Apple Silicon Mac | 옵션을 뺀다 | - |

다운로드 용량은 PyTorch만 잰 것이며 설치하면 더 커진다. 그래픽카드는 다음 명령으로 확인한다.

```
nvidia-smi --query-gpu=name,memory.total,memory.free --format=csv
```

## 3. 준비

| OS | uv | FFmpeg |
|---|---|---|
| Windows | `winget install astral-sh.uv` | `winget install Gyan.FFmpeg` |
| macOS | `brew install uv` | `brew install ffmpeg` |
| Linux | `curl -LsSf https://astral.sh/uv/install.sh \| sh` | `sudo apt-get install ffmpeg` |

설치한 뒤 터미널을 새로 연다. Transkun은 PATH에 있는 `ffmpeg`와 `ffprobe`를 모두 쓰므로 imageio-ffmpeg만으로는 부족하다.
`uv tool`은 도구마다 별도 환경을 만들어 기존 Python 패키지를 건드리지 않는다.

## 4. 설치

GPU를 쓸 때만 아래 `cpu`를 2번 표의 값으로 바꾼다. Apple Silicon에서는 `--torch-backend=cpu`를 뺀다.

Transkun, Windows:

```
uv tool install --python 3.11 --torch-backend=cpu --with "setuptools<81" --with "ncls==0.0.68" transkun
```

Transkun, macOS와 Linux:

```
uv tool install --python 3.11 --torch-backend=cpu --with "setuptools<81" transkun
```

버전을 고정한 이유: Transkun이 쓰는 `pkg_resources`는 setuptools 82에서 빠졌고, `pydub`이 쓰는 `audioop`은 Python 3.13에서
빠졌다. `ncls`는 0.0.68이 Windows용 설치 파일이 있는 마지막 버전이며 Python 3.11까지만 지원한다. 2026-12-17에 확인했다.

muScriptor:

```
uv tool install --python 3.11 --torch-backend=cpu muscriptor
```

[small 모델 페이지](https://huggingface.co/MuScriptor/muscriptor-small)에서 조건에 동의하고 로그인하면 첫 실행 때 모델을 받는다.

```
uvx hf auth login
```

## 5. 실행

필요한 구간만 잘라 넣는다. 예시는 1분 2초부터 12초 동안이다.

muScriptor:

```
ffmpeg -ss 62 -t 12 -i original.wav part.wav
muscriptor transcribe part.wav --model small --output part.mid
```

Transkun에는 **MP3**를 넣는다. 확장자와 관계없이 MP3로 읽으므로 WAV는 바꿔서 넣는다.

```
ffmpeg -ss 62 -t 12 -i original.wav -b:a 320k part.mp3
transkun part.mp3 part.mid
```

NVIDIA용으로 설치했으면 Transkun 명령 끝에 `--device cuda`를 붙인다. 기본값은 CPU다. muScriptor는 장치를 스스로 고른다.

## 6. 막힐 때

| 증상 | 할 일 |
|---|---|
| `No module named 'pkg_resources'` 또는 `'audioop'`, `ncls` 빌드 오류 | 4번 명령을 그대로 쓰고 `--reinstall`을 더한다 |
| `ffprobe`나 `ffmpeg`를 찾지 못함 | 3번의 FFmpeg를 설치하고 터미널을 새로 연다 |
| `Header missing`, 빈 결과 | WAV를 넣었다. MP3로 바꾼다 |
| `Torch not compiled with CUDA enabled` | `cu126` 또는 `cu128`로 바꾸고 `--reinstall`을 더한다 |
| `CUDA out of memory` | 그래픽 메모리를 쓰는 프로그램을 닫거나 `--device cpu`를 쓴다 |
| muScriptor 모델이 401 또는 403 | 모델 페이지에서 동의했는지, 로그인했는지 확인한다 |

지우기: `uv tool uninstall transkun`, `uv tool uninstall muscriptor`. 받은 muScriptor 모델은 Hugging Face 캐시
(기본 `~/.cache/huggingface`)에 남는다.

## 7. 사용 조건

- Transkun: 코드와 함께 배포되는 모델 모두 패키지의 MIT 라이선스로 배포된다.
- muScriptor: 코드는 MIT, 모델은 **비상업용**(CC BY-NC 4.0)이다. 모델 페이지는 필요한 권리가 없는 음원의 채보를 금지한다.
- notewright는 음원을 내려받지 않는다. 사용자가 가진 파일을 쓴다.
