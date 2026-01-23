import { useEffect, useMemo, useRef, useState } from "react";

export default function StreamingViewer({ signalingUrl }) {
  const videoRef = useRef(null);
  const [status, setStatus] = useState("idle");
  const [lastMessage, setLastMessage] = useState("");

  const wsUrl = useMemo(() => {
    if (signalingUrl) return signalingUrl;
    if (typeof window === "undefined") return "";
    const protocol = window.location.protocol === "https:" ? "wss" : "ws";
    return `${protocol}://${window.location.host}/ws`;
  }, [signalingUrl]);

  useEffect(() => {
    if (!wsUrl) return;
    let pc = null;
    let ws = null;
    let dataChannel = null;
    let stopped = false;

    const cleanup = () => {
      if (dataChannel) {
        dataChannel.onmessage = null;
        dataChannel.close();
        dataChannel = null;
      }
      if (pc) {
        pc.ontrack = null;
        pc.onicecandidate = null;
        pc.ondatachannel = null;
        pc.close();
        pc = null;
      }
      if (ws) {
        ws.onopen = null;
        ws.onmessage = null;
        ws.onclose = null;
        ws.close();
        ws = null;
      }
      if (videoRef.current) {
        videoRef.current.srcObject = null;
      }
      setStatus("idle");
    };

    const start = () => {
      setStatus("connecting");
      ws = new WebSocket(wsUrl);

      ws.onopen = () => {
        if (stopped) return;
        pc = new RTCPeerConnection({
          iceServers: [{ urls: "stun:stun.l.google.com:19302" }],
        });

        pc.ontrack = (event) => {
          if (videoRef.current && event.streams[0]) {
            videoRef.current.srcObject = event.streams[0];
          }
        };

        pc.ondatachannel = (event) => {
          dataChannel = event.channel;
          dataChannel.onmessage = (msgEvent) => {
            setLastMessage(String(msgEvent.data || ""));
          };
        };

        pc.onicecandidate = (event) => {
          if (event.candidate && ws) {
            ws.send(JSON.stringify({ type: "candidate", candidate: event.candidate }));
          }
        };

        pc.onconnectionstatechange = () => {
          if (pc) setStatus(pc.connectionState);
        };

        ws.send(JSON.stringify({ type: "ready" }));
      };

      ws.onmessage = async (ev) => {
        if (!pc) return;
        const msg = JSON.parse(ev.data);
        if (msg.type === "offer") {
          await pc.setRemoteDescription(msg.sdp);
          const answer = await pc.createAnswer();
          await pc.setLocalDescription(answer);
          ws.send(JSON.stringify({ type: "answer", sdp: pc.localDescription }));
        } else if (msg.type === "candidate") {
          try {
            await pc.addIceCandidate(msg.candidate);
          } catch {
            // ignore
          }
        }
      };

      ws.onclose = () => {
        if (!stopped) setStatus("disconnected");
      };
    };

    start();

    return () => {
      stopped = true;
      cleanup();
    };
  }, [wsUrl]);

  return (
    <div className="camera-stream">
      <video ref={videoRef} className="camera-video" autoPlay playsInline muted />
      <div className="camera-status">상태: {status}</div>
      {lastMessage && <div className="camera-pipe">{lastMessage}</div>}
    </div>
  );
}
