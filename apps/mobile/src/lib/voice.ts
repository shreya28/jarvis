import { createAudioPlayer, setAudioModeAsync } from "expo-audio";
import { File, Paths } from "expo-file-system";

/** Recording mode on, so the microphone can be used (only while the owner holds the button). */
export async function prepareToRecord(): Promise<void> {
  await setAudioModeAsync({ allowsRecording: true, playsInSilentMode: true });
}

export async function recordingBytes(uri: string): Promise<Uint8Array> {
  const file = new File(uri);
  const bytes = await file.bytes();
  // Recordings are not kept: the file is deleted as soon as it has been read.
  try {
    file.delete();
  } catch {
    // already gone
  }
  return bytes;
}

/** Plays JARVIS's spoken reply (WAV from the server), then deletes the temporary file. */
export async function playReply(wav: ArrayBuffer): Promise<void> {
  await setAudioModeAsync({ allowsRecording: false, playsInSilentMode: true });
  const file = new File(Paths.cache, `reply-${Date.now()}.wav`);
  await file.write(new Uint8Array(wav));
  const player = createAudioPlayer(file.uri);
  const sub = player.addListener("playbackStatusUpdate", (s) => {
    if (s.didJustFinish) {
      sub.remove();
      player.remove();
      try {
        file.delete();
      } catch {
        // ignore
      }
    }
  });
  player.play();
}
