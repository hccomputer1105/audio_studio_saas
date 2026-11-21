import torch
import soundfile as sf
import torchaudio


def _sf_load(filepath, *args, **kwargs):
    data, samplerate = sf.read(str(filepath), dtype="float32", always_2d=True)
    # soundfile devuelve (frames, channels); torchaudio espera (channels, frames)
    tensor = torch.from_numpy(data.T.copy())
    return tensor, samplerate


def _sf_save(filepath, src, sample_rate, *args, **kwargs):
    # src tiene forma (channels, frames); soundfile espera (frames, channels)
    data = src.detach().cpu().numpy().T
    sf.write(str(filepath), data, sample_rate)


torchaudio.load = _sf_load
torchaudio.save = _sf_save