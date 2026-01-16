### AI 활용 조사

팀 주제 : 뇌졸중 마비 환자들의 편마비 재활 운동을 도와주는 AIoT 기기

이사용자의 운동 영상을 기반으로 사용자의 중증도 정도를 예측하고 LLM과 연결하여 환자 리포트를 제공하여 의료진의 편의 뿐만 아니라 환자들도 자신의 상태를 보기 쉽게 판단할 수 있는 VLM AI 모델을 학습시킬 계획

데이터 링크 : https://aihub.or.kr/aihubdata/data/view.do?pageIndex=1&currMenu=115&topMenu=100&srchOptnCnd=OPTNCND001&searchKeyword=%EC%9E%90%EC%84%B8&srchDetailCnd=DETAILCND001&srchOrder=ORDER001&srchPagePer=20&srchDataRealmCode=REALM006&aihubDataSe=data&dataSetSn=219

-> 안심존 데이터로 활용 못 할 수 있어서 AI 모델 활용만 고려

데이터 링크 : https://aihub.or.kr/aihubdata/data/view.do?pageIndex=1&currMenu=115&topMenu=100&srchOptnCnd=OPTNCND001&searchKeyword=%EC%9E%90%EC%84%B8&srchDetailCnd=DETAILCND001&srchOrder=ORDER001&srchPagePer=20&srchDataRealmCode=REALM006&aihubDataSe=data&dataSetSn=209

-> 재활 자세 추정 정확도 향상용 데이터

모델 활용 계획

| 모델명            | 특징                  | 학습 방식                    | 최소 필요 VRAM | 권장 VRAM | 비고            |
| -------------- | ------------------- | ------------------------ | ---------- | ------- | ------------- |
| LLaVA 1.5 7B   | 이미지 + 텍스트 기반 대표 VLM | Full fine tuning 또는 LoRA | 약 24GB     | 40GB 이상 | 재활 리포트 생성에 적합 |
| LLaVA 1.5 13B  | 추론 능력 향상            | LoRA 권장                  | 약 40GB     | 80GB    | 의료 문장 품질 우수   |
| Qwen2 VL 7B    | 의료 도메인 확장성 우수       | LoRA                     | 약 24GB     | 40GB    | 한국어 대응 용이     |
| Qwen2 VL 14B   | 복잡한 영상 이해           | LoRA 필수                  | 약 48GB     | 80GB    | 서버 환경 필수      |
| InternVL 2 8B  | 멀티모달 성능 우수          | LoRA                     | 약 32GB     | 48GB    | 연구용으로 안정적     |
| InternVL 2 20B | 고성능 분석 모델           | Full tuning 불가           | 약 80GB     | 80GB 이상 | 대형 서버 전용      |

-> LLM 모델을 따로 학습하지 않고 Vision Encoder만 학습하고 LLM은 GMS를 활용할 계획도 가지고 있음

### 추가 사항

같은 도메인 앱 테스트
- 영상을 직접 따라해야해서 정확한 동작을 잘 모르고 그게 익숙치 않은 고령층은 사용이 어려웠음
- UI 또한 고령층이 사용하긴 어려움
- 동작도 뇌졸중 후 편마비를 위한 운동보다는 혈액순환을 위한 운동 등으로 구성되어 있음

온디바이스 자세 추정 제로샷 정확도 테스트
- 경량, 기본 모델은 정확도가 떨어짐
- 헤비 모델은 정확도가 좋으나 지연이 생김

-> GPU 활용 가능한 다른 모델 테스트 필요