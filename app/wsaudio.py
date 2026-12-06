"""Call audio over a plain WebSocket (works behind any HTTPS reverse proxy, e.g. Dokploy/Traefik).

Wire format
  browser -> server : binary, PCM16 little-endian, mono, 16 kHz
  server -> browser : binary, PCM16 little-endian, mono, 24 kHz
                      text {"type": "interrupt"} when the caller talks over Mitu (flush playback)
"""

import json

from pipecat.frames.frames import AudioRawFrame, Frame, InputAudioRawFrame, InterruptionFrame
from pipecat.serializers.base_serializer import FrameSerializer

IN_RATE = 16000
OUT_RATE = 24000


class BrowserPCMSerializer(FrameSerializer):
    def __init__(self):
        super().__init__(FrameSerializer.InputParams(audio_in_sample_rate=IN_RATE, audio_out_sample_rate=OUT_RATE))

    async def serialize(self, frame: Frame) -> str | bytes | None:
        if isinstance(frame, InterruptionFrame):
            await self._reset_audio_out()
            return json.dumps({"type": "interrupt"})
        if isinstance(frame, AudioRawFrame):
            data = await self._resample_audio_out(frame)
            return data or None
        return None

    async def deserialize(self, data: str | bytes) -> Frame | None:
        if isinstance(data, (bytes, bytearray)) and data:
            audio = await self._resample_audio_in(bytes(data))
            if audio:
                return InputAudioRawFrame(audio=audio, num_channels=1, sample_rate=self._sample_rate)
        return None
