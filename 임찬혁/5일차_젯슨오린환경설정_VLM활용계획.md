### 젯슨오린환경설정

- TensorRT 및 GPU 설정
- cuda 설정
- 가상환경 설정

1️⃣ Jetson 환경 정리

JetPack 6.2

CUDA 12.6

TensorRT 10.3
👉 이건 이미 다 확인 완료

2️⃣ CUDA 가능한 PyTorch 확보

CPU torch 제거

Jetson 전용 CUDA torch 설치
👉 torch.cuda.is_available() == True 확인 완료

3️⃣ OpenMMLab 런타임 스택 준비

mmcv

mmdet

mmpose
👉 import 전부 OK, CUDA 사용 가능 상태

4️⃣ mmdeploy 빌드 (← 지금 여기)

TensorRT backend를 포함해서 C++ 쪽 엔진을 빌드

이게 있어야

ONNX → TensorRT 변환

custom op

FP16 엔진 생성

실시간 추론
이 가능함

👉 지금 하고 있는 cmake + build가 바로 이 단계

### VLM 활용 계획 구체화

- 전체 VLM 활용은 x
- 자세 추정 AI를 통해 파라미터를 추출하고 이를 GMS와 연동하여 환자 요약 리포트 생성
- 환자 요약 리포트는 치료사와 재활의가 환자의 운동을 직접 보지 않고도 알 수 있도록 보조

- 고도화 계획으로 GMS가 아니라 경량 LLM 튜닝을 통해 별도의 API, 서버 없이 온디바이스 내애서 환자리포트 생성

- AIoT 기기와 백엔드에서 통신해야 하는 구조 확정 및 Vision모델과 LLM 모델 데이터 및 모델 찾기
