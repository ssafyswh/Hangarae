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


![alt text](graph/image-1.png)



### 2) Jetson <-> Backend <-> Frontend (Cloud & Control)

![alt text](graph/image-2.png)


![alt text](graph/image-3.png)

