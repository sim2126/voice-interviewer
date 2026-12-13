"use client";

import { ConnectionState, createLocalAudioTrack, LocalAudioTrack, Room, RoomEvent, Track, type RemoteParticipant, type RemoteTrack } from "livekit-client";
import { useCallback, useEffect, useRef, useState } from "react";
import { requestApi } from "./api";

type VoiceState = "idle" | "joining" | "online" | "reconnecting" | "disconnected";

export function useVoiceRoom(id: string) {
  const roomRef = useRef<Room | null>(null);
  const micRef = useRef<LocalAudioTrack | null>(null);
  const audioRef = useRef(new Map<RemoteTrack, HTMLMediaElement>());
  const generation = useRef(0);
  const [connection, setConnection] = useState<VoiceState>("idle");
  const [agentState, setAgentState] = useState("");
  const [hasAgent, setHasAgent] = useState(false);
  const [audioBlocked, setAudioBlocked] = useState(false);
  const [muted, setMuted] = useState(false);
  const [micBlocked, setMicBlocked] = useState(false);

  const close = useCallback(() => {
    generation.current++;
    const room = roomRef.current;
    roomRef.current = null;
    micRef.current?.stop();
    micRef.current = null;
    for (const [track, element] of audioRef.current) {
      track.detach(element);
      element.remove();
    }
    audioRef.current.clear();
    if (room) void room.disconnect();
  }, []);

  useEffect(() => close, [close]);

  async function checkMic() {
    if (micRef.current && micRef.current.mediaStreamTrack.readyState === "live") return micRef.current;
    const attempt = generation.current;
    try {
      const track = await createLocalAudioTrack({ echoCancellation: true, noiseSuppression: true, autoGainControl: true });
      if (generation.current !== attempt) {
        track.stop();
        throw new Error("Microphone check cancelled");
      }
      micRef.current = track;
      track.mediaStreamTrack.addEventListener("ended", () => {
        if (micRef.current === track) {
          setMicBlocked(true);
          void roomRef.current?.localParticipant.setAttributes({ "interview.ready": "no" }).catch(() => {});
        }
      }, { once: true });
      setMicBlocked(false);
      return track;
    } catch (error) {
      if (generation.current === attempt) setMicBlocked(true);
      throw error;
    }
  }

  async function signalReady(room: Room) {
    if (roomRef.current !== room || room.state !== ConnectionState.Connected) return;
    const micReady = micRef.current?.mediaStreamTrack.readyState === "live" &&
      !!room.localParticipant.getTrackPublication(Track.Source.Microphone);
    const ready = room.canPlaybackAudio && micReady && audioRef.current.size > 0;
    await room.localParticipant.setAttributes({ "interview.ready": ready ? "yes" : "no" });
  }

  async function connect(token: string) {
    if (roomRef.current) close();
    const attempt = generation.current;
    const track = await checkMic();
    if (generation.current !== attempt) return;
    setConnection("joining");
    setHasAgent(false);
    setAgentState("");
    setAudioBlocked(false);
    const room = new Room();
    roomRef.current = room;
    const current = () => roomRef.current === room;
    const readinessChanged = () => void signalReady(room).catch(() => {});

    function syncAgent(participant: RemoteParticipant) {
      if (!current() || !participant.isAgent) return;
      setAgentState(participant.attributes["lk.agent.state"] ?? "");
    }

    room.on(RoomEvent.TrackSubscribed, (remote, _publication, participant) => {
      if (!current() || remote.kind !== Track.Kind.Audio || !participant.isAgent) return;
      const element = remote.attach();
      element.hidden = true;
      document.body.append(element);
      audioRef.current.set(remote, element);
      setHasAgent(true);
      syncAgent(participant);
      readinessChanged();
    });
    room.on(RoomEvent.TrackUnsubscribed, (remote) => {
      if (!current()) return;
      const element = audioRef.current.get(remote);
      if (!element) return;
      remote.detach(element);
      element.remove();
      audioRef.current.delete(remote);
      setHasAgent(audioRef.current.size > 0);
      if (!audioRef.current.size) setAgentState("");
      readinessChanged();
    });
    room.on(RoomEvent.ParticipantAttributesChanged, (_changed, participant) => {
      if (participant !== room.localParticipant) syncAgent(participant as RemoteParticipant);
    });
    room.on(RoomEvent.AudioPlaybackStatusChanged, (canPlay) => {
      if (!current()) return;
      setAudioBlocked(!canPlay);
      readinessChanged();
    });
    room.on(RoomEvent.Reconnecting, () => { if (current()) setConnection("reconnecting"); });
    room.on(RoomEvent.Reconnected, () => {
      if (current()) {
        setConnection("online");
        readinessChanged();
      }
    });
    room.on(RoomEvent.Disconnected, () => {
      if (current()) {
        setConnection("disconnected");
        setHasAgent(false);
        setAgentState("");
      }
    });

    try {
      const grant = await requestApi<{ url: string; token: string }>(`/interviews/${id}/join`, { method: "POST", token });
      if (!current()) return;
      await room.connect(grant.url, grant.token);
      if (!current()) return;
      await room.localParticipant.publishTrack(track, { source: Track.Source.Microphone });
      await signalReady(room);
      if (!current()) return;
      setMuted(false);
      setConnection("online");
      setAudioBlocked(!room.canPlaybackAudio);
    } catch (error) {
      if (current()) {
        close();
        setConnection("disconnected");
      }
      throw error;
    }
  }

  async function enableAudio() {
    const room = roomRef.current;
    if (!room) return;
    await room.startAudio();
    setAudioBlocked(!room.canPlaybackAudio);
    await signalReady(room);
  }

  async function toggleMute() {
    const track = micRef.current;
    if (!track) return;
    if (track.isMuted) await track.unmute();
    else await track.mute();
    setMuted(track.isMuted);
  }

  return { checkMic, connect, close, connection, agentState, hasAgent, muted, micBlocked, audioBlocked, enableAudio, toggleMute };
}
