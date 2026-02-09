# Dataset Pseudo Labeling 및 Annotation 생성

본 문서는 **YOLO11-pose 모델 학습을 위한 데이터셋 생성 과정**과  
**MMPose 기반 pseudo labeling을 활용한 keypoint annotation 전략 및 scripts 파일**을 정리한 문서이다.

본 단계의 목적은 다음과 같다.

- 재활 동작 분석에 적합한 전신 keypoint 데이터 확보  
- 관절 끝(발 포함) keypoint 정밀도 확보  
- YOLO11 pose 학습에 바로 활용 가능한 annotation 생성  

---

### Not included in git
- raw datasets (COCO, HICO)
- processed annotations
- extracted images


### Workflow
1. Run filtering scripts in `scripts/`
2. Generate image list txt files
3. Extract images into `input_images/`


### Folder Structure
```
00_dataset
|- scripts
|- input_images
|- outputs
|- train2017  # coco train dataset
|- val2017 # coco valid dataset
|- hico/images # hico dataset
|- annotations_trainval2017/annotations # coco dataset annotations
|- annotations_hico/annotations

```
- 다운로드 받은 파일 그대로 사용


## 1. Dataset 구성 개요

### 1.1 데이터 출처

- COCO WholeBody 데이터셋 + HICO dataset
- 전신이 명확히 인식되는 사람 이미지를 대상으로 선별  
  
#### Dataset
본 연구에서는 공개 데이터셋을 기반으로 학습 데이터를 구성하였다.

- [COCO Dataset](https://cocodataset.org/#download)  
  - 사람 keypoint annotation을 포함한 대규모 객체 인식 데이터셋
  - WholeBody annotation을 활용하여 전신 pose 인식 기준 확보

- [HICO Dataset](https://umich-ywchao-hico.github.io/)  
  - 사람 행동 및 자세 다양성이 풍부한 데이터셋
  - 재활 동작과 유사한 전신 자세 보강 목적

---

### 1.2 Keypoint 정의

본 프로젝트에서는 기존 **COCO 17 keypoint**에 발 움직임 분석을 위한 keypoint를 추가하여  
**총 21개 keypoint**를 정의하였다.

#### 구성

- 기존 COCO 17 keypoint  
  - nose, eyes, ears  
  - shoulders, elbows, wrists  
  - hips, knees, ankles  

- 추가 keypoint 4개  
  - 좌 / 우 toe  
  - 좌 / 우 heel (뒤꿈치)  

이를 통해 재활 도메인에서 중요한 **하체 균형, 발 지지, 체중 이동 정보**를 보다 정밀하게 반영하고자 하였다.


## 2. Pseudo Labeling 전략

### 2.1 MMPose 모델 활용

정답 라벨이 존재하지 않거나 부족한 데이터에 대해 **MMPose 모델을 활용한 pseudo labeling**을 수행하였다.

#### 사용 목적

- 대규모 수동 라벨링 비용 감소  
- 일관된 keypoint 기준 확보  
- 전신 pose 인식 안정성 확보  

MMPose는 기존 COCO 기반 keypoint 추정 성능이 우수하여 pseudo label 생성의 기준 모델로 적합하다고 판단하였다.

---

### 2.2 전신 인식 데이터 필터링

pseudo labeling 이전 단계에서 **사람 전신이 명확히 인식되는 데이터만을 선별**하였다.

#### 필터링 기준

- 상체와 하체가 모두 프레임 내에 포함된 경우  
- 주요 관절 및 발 keypoint가 누락되지 않은 경우  
- 극단적인 가림(occlusion)이나 해상도 저하가 없는 경우  

이 과정을 통해 **약 21,000장의 전신 인식 이미지**가 최종적으로 선별되었다.

이러한 필터링은 잘못된 pseudo label이 학습에 미치는 영향을 최소화하기 위한 조치였다.


## 3. Keypoint GT 생성

### 3.1 Pseudo Keypoint 생성

선별된 이미지에 대해 MMPose 모델을 적용하여 **21개 keypoint에 대한 좌표를 추정**하였다.

#### 출력 정보

- keypoint 좌표 (x, y)  
- confidence score  

이 결과를 기반으로 각 이미지에 대한 **keypoint GT**를 생성하였다.

---

### 3.2 품질 관리 및 정제

pseudo label 특성상 모든 keypoint가 항상 정확하다고 가정할 수 없기 때문에 다음과 같은 기준을 적용하여 정제하였다.

- confidence score 기반 필터링  
- 극단적인 좌표 이상치 제거  
- 프레임 외부 keypoint 제거  

이를 통해 학습에 악영향을 줄 수 있는 **노이즈 라벨을 최대한 배제**하였다.

---

## 4. YOLO11 Pose Annotation 변환

### 4.1 YOLO Pose Annotation 포맷

YOLO11 pose 모델 학습을 위해  
keypoint GT를 **YOLO 학습용 annotation 포맷**으로 변환하였다.

변환된 annotation은 다음 정보를 포함한다.

- class id  
- bounding box (cx, cy, w, h) – normalized  
- keypoints (x, y, visibility) – normalized  

각 이미지에 대해 `.txt` 파일로 저장되며,  
YOLO 학습 시 `images` 디렉터리와 **1:1로 매칭**된다.

---

### 4.2 Annotation 저장 방식

- 이미지 파일  
  - `.jpg` / `.png`  

- annotation 파일  
  - `.txt`  

- 파일명은 이미지와 동일하게 유지  

이러한 구조를 통해  
추후 **YOLO11m-pose 및 YOLO11n-pose 학습 시**  
별도의 추가 전처리 없이 바로 활용 가능하도록 구성하였다.

---

## 5. Dataset 분할 및 활용

- train / validation split 고정  
- 실험 간 데이터 변동 최소화를 위해 split 기준 유지  
- YOLO11m fine-tuning 및 증류 실험에 동일 데이터셋 사용  

이를 통해  
모델 구조 및 학습 전략에 따른 성능 차이를  
**데이터 편차 없이 비교**할 수 있도록 하였다.

---

## 6. 본 단계의 한계 및 고려 사항

- pseudo labeling 특성상 완벽한 GT는 아님  
- 복잡한 자세나 발 가림이 심한 경우 오차 발생 가능  

따라서 본 데이터셋은 절대적 정답이 아닌 **학습을 위한 합리적 근사치**로 활용하였다.

이러한 한계를 인지한 상태에서 모델 성능 향상 여부는 **validation 결과를 기준으로 판단**하였다.

