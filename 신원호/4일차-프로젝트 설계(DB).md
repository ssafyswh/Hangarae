## DB 구조 설계

### ERD

```mermaid
erDiagram
  PATIENT ||--o{ SEQUENCE : has
  SEQUENCE ||--o{ SESSION : contains
  EXERCISE_MASTER ||--o{ SESSION : performed_in
  SESSION ||--o{ TRY : has

  EXERCISE_MASTER ||--o{ EXERCISE_JOINT_MAPPING : defines
  JOINT_MASTER ||--o{ EXERCISE_JOINT_MAPPING : used_in

  EXERCISE_MASTER ||--o{ EXERCISE_SENSOR_MAPPING : defines
  SENSOR_MASTER ||--o{ EXERCISE_SENSOR_MAPPING : used_in

  PATIENT ||--o{ EXERCISE_PATIENT_MAPPING : assigned
  EXERCISE_MASTER ||--o{ EXERCISE_PATIENT_MAPPING : assigned

  FAIL_MASTER ||--o{ TRY : results_in

  PATIENT {
    bigint patient_id PK
    text name
    date birth_date
    text gender
    timestamptz created_at
  }

  THERAPIST {
    bigint therapist_id PK
    text name
    text license_no
    timestamptz created_at
  }

  DEVICE {
    text device_id PK
    text model
    text firmware_version
    timestamptz registered_at
    boolean occupied
  }

  EXERCISE_MASTER {
    bigint exercise_id PK
    text name
    text description
    timestamptz created_at
  }

  JOINT_MASTER {
    smallint joint_id PK
    text joint_name
  }

  SENSOR_MASTER {
    smallint sensor_id PK
    text sensor_name
    text input_unit
  }

  FAIL_MASTER {
    smallint fail_id PK
    text fail_name
    text fail_description
  }

  EXERCISE_JOINT_MAPPING {
    bigint exercise_id FK
    smallint joint_id FK
    text role
    PK "exercise_id,joint_id"
  }

  EXERCISE_SENSOR_MAPPING {
    bigint exercise_id FK
    smallint sensor_id FK
    text role
    PK "exercise_id,sensor_id"
  }

  EXERCISE_PATIENT_MAPPING {
    bigint exercise_id FK
    bigint patient_id FK
    text goal_vision
    text goal_sensor
    PK "exercise_id,patient_id"
  }

  SEQUENCE {
    bigint sequence_id PK
    bigint patient_id FK
    timestamptz started_at
    timestamptz ended_at
  }

  SESSION {
    bigint session_id PK
    bigint sequence_id FK
    bigint exercise_id FK
    text goal
    timestamptz started_at
    timestamptz ended_at
  }

  TRY {
    bigint tri_id PK
    bigint session_id FK
    text goal_vision
    text goal_sensor
    smallint fail_id FK
    timestamptz started_at
    timestamptz ended_at
  }
```
