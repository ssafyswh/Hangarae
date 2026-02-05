### System Overview

- **Jetson Orin Nano** performs on-device AI pose estimation using RGB/Depth data from RealSense D435i.
- **Wireless sensor devices** (weight sensor, IMU) use ESP8266 and transmit data via UDP over Wi-Fi.
- **Camera vertical motion** is controlled by a stepper motor driven by Arduino UNO, communicating with Jetson over serial.
- All processed pose data and sensor metrics are transmitted to **Redis (EC2)** and delivered to the frontend.
- A separate **Jetson Management Backend (EC2)** keeps a WebSocket session with Jetson and receives periodic heartbeat signals.
- Frontend periodically checks Jetson connection status through the management backend, and sends service restart/stop commands through the same path.
- **Jetson Service Controller** manages the runtime state of project services (AI/UDP/Serial, etc.); it does **not** reboot or power-off the Jetson device itself.

### Abbreviation Legend

- `ESP-W`: ESP8266 (Weight)
- `ESP-I`: ESP8266 (IMU)


### 1) Jetson <-> Sensor Boards (Local Device Network)

![alt text](graph/image.png)

```mermaid
%%{init: {
  'theme': 'base',
  'themeVariables': {
    'fontFamily': 'Pretendard, Noto Sans KR, Arial',
    'fontSize': '15px',
    'primaryColor': '#eef4ff',
    'primaryTextColor': '#1f2937',
    'primaryBorderColor': '#5b8def',
    'lineColor': '#64748b',
    'clusterBkg': '#f8fafc',
    'clusterBorder': '#cbd5e1'
  }
}}%%
flowchart TB
  subgraph JET["Jetson (On-device)"]
    direction TB
    AI["AI Pose Service"]
    UDP["UDP Receiver Service"]
    SER["Serial Control Service"]
  end

  CAM["RealSense"]

  subgraph SENSORS["Sensor Boards"]
    direction TB
    W["ESP-W"]
    I["ESP-I"]
  end

  subgraph MOTION["Camera Motion"]
    direction TB
    UNO["Arduino UNO"]
    STEP["Stepper"]
    RACK["Rack & Pinion"]
  end

  CAM -->|USB| AI
  W -->|UDP/Wi-Fi| UDP
  I -->|UDP/Wi-Fi| UDP

  SER <--> |Serial| UNO
  UNO --> STEP
  STEP --> RACK
  RACK --- CAM

  classDef jet fill:#eaf2ff,stroke:#4f7dd4,stroke-width:1.4px,color:#0f172a,rx:10px,ry:10px;
  classDef sensor fill:#ecfeff,stroke:#0891b2,stroke-width:1.4px,color:#083344,rx:10px,ry:10px;
  classDef motion fill:#fff7ed,stroke:#f59e0b,stroke-width:1.4px,color:#7c2d12,rx:10px,ry:10px;
  classDef io fill:#f5f3ff,stroke:#8b5cf6,stroke-width:1.4px,color:#4c1d95,rx:10px,ry:10px;

  style JET fill:#f8fafc,stroke:#cbd5e1,stroke-width:1.2px,rx:14px,ry:14px;
  style SENSORS fill:#f8fafc,stroke:#cbd5e1,stroke-width:1.2px,rx:14px,ry:14px;
  style MOTION fill:#f8fafc,stroke:#cbd5e1,stroke-width:1.2px,rx:14px,ry:14px;

  class AI,UDP,SER jet;
  class W,I sensor;
  class UNO,STEP,RACK motion;
  class CAM io;
```

![alt text](graph/image-1.png)


```mermaid
%%{init: {
  'theme': 'base',
  'themeVariables': {
    'fontFamily': 'Pretendard, Noto Sans KR, Arial',
    'fontSize': '15px',
    'actorBkg': '#eef4ff',
    'actorBorder': '#5b8def',
    'actorTextColor': '#1f2937',
    'signalColor': '#475569',
    'signalTextColor': '#334155',
    'labelBoxBkgColor': '#f8fafc',
    'labelBoxBorderColor': '#cbd5e1',
    'labelTextColor': '#334155'
  }
}}%%
sequenceDiagram
  autonumber
  participant CAM as RealSense
  participant AI as AI Pose Service
  participant W as ESP-W
  participant I as ESP-I
  participant UDP as UDP Receiver Service
  participant SER as Serial Control Service
  participant UNO as Arduino UNO
  participant STEP as Stepper

  CAM->>AI: RGB/Depth (USB)
  W->>UDP: weight UDP packet
  I->>UDP: imu UDP packet

  SER->>UNO: Serial command
  UNO->>STEP: Motor control signal
  STEP-->>SER: Status/acknowledgement
```


### 2) Jetson <-> Backend <-> Frontend (Cloud & Control)

![alt text](graph/image-2.png)

```mermaid
%%{init: {
  'theme': 'base',
  'themeVariables': {
    'fontFamily': 'Pretendard, Noto Sans KR, Arial',
    'fontSize': '15px',
    'primaryColor': '#eef4ff',
    'primaryTextColor': '#1f2937',
    'primaryBorderColor': '#5b8def',
    'lineColor': '#64748b',
    'clusterBkg': '#f8fafc',
    'clusterBorder': '#cbd5e1'
  }
}}%%
flowchart TB
  subgraph JET["Jetson (On-device)"]
    direction TB
    subgraph CORE["Data & Streaming Services"]
      direction TB
      AI["AI Pose Service"]
      UDP["UDP Receiver Service"]
      STR["WebRTC Streaming Service"]
    end
    CTRL["Jetson Service Controller"]
  end

  subgraph CLOUD["Backend (EC2)"]
    REDIS["Redis"]
    JM["Jetson Management Backend"]
  end

  FE["Frontend"]

  AI -->|Pose/Metrics| REDIS
  UDP -->|Sensor Data| REDIS
  REDIS -->|Pose/Sensor Stream| FE
  STR -->|WebRTC| FE

  CTRL -->|WebSocket + Heartbeat| JM
  FE -->|Connection Status Poll| JM
  FE -->|Service Restart/Stop| JM
  JM -->|Service Control Command| CTRL

  CTRL -.->|Start/Stop/Restart| AI
  CTRL -.->|Start/Stop/Restart| UDP
  CTRL -.->|Start/Stop/Restart| STR

  classDef jet fill:#eaf2ff,stroke:#4f7dd4,stroke-width:1.4px,color:#0f172a,rx:10px,ry:10px;
  classDef cloud fill:#ecfeff,stroke:#0891b2,stroke-width:1.4px,color:#083344,rx:10px,ry:10px;
  classDef control fill:#fff7ed,stroke:#f59e0b,stroke-width:1.4px,color:#7c2d12,rx:10px,ry:10px;
  classDef ui fill:#f5f3ff,stroke:#8b5cf6,stroke-width:1.4px,color:#4c1d95,rx:10px,ry:10px;

  style JET fill:#f8fafc,stroke:#cbd5e1,stroke-width:1.2px,rx:14px,ry:14px;
  style CORE fill:#f8fafc,stroke:#cbd5e1,stroke-width:1.2px,rx:14px,ry:14px;
  style CLOUD fill:#f8fafc,stroke:#cbd5e1,stroke-width:1.2px,rx:14px,ry:14px;

  class AI,UDP,STR jet;
  class REDIS,JM cloud;
  class CTRL control;
  class FE ui;
```

![alt text](graph/image-3.png)

```mermaid
%%{init: {
  'theme': 'base',
  'themeVariables': {
    'fontFamily': 'Pretendard, Noto Sans KR, Arial',
    'fontSize': '15px',
    'actorBkg': '#eef4ff',
    'actorBorder': '#5b8def',
    'actorTextColor': '#1f2937',
    'signalColor': '#475569',
    'signalTextColor': '#334155',
    'labelBoxBkgColor': '#f8fafc',
    'labelBoxBorderColor': '#cbd5e1',
    'labelTextColor': '#334155'
  }
}}%%
sequenceDiagram
  autonumber
  participant CTRL as Jetson Service Controller
  participant AI as AI Pose Service
  participant UDP as UDP Receiver Service
  participant STR as WebRTC Streaming Service
  participant JM as Jetson Management Backend
  participant R as Redis
  participant FE as Frontend

  CTRL->>JM: WebSocket connect + periodic heartbeat
  JM-->>JM: Set online/offline

  AI->>R: Store pose metrics
  UDP->>R: Store sensor data
  R-->>FE: Stream pose+sensor data
  STR-->>FE: Realtime video (WebRTC)

  FE->>JM: Poll Jetson connection status
  JM-->>FE: Status response
  FE->>JM: Request service restart/stop
  JM->>CTRL: Forward service control command
  CTRL-->>JM: Command result ack
  JM-->>FE: Command result
```
