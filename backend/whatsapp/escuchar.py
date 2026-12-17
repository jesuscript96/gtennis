"""Pasa a texto una nota de voz aquí mismo, sin mandarla a nadie (Whisper, con
faster-whisper). Va en un proceso aparte que se cierra al acabar: el modelo
ocupa casi 1 GB y así no se queda en la memoria del servidor.

    python -I escuchar.py <audio> <idioma> <modelo> [<pista>]

`pista`: nombres que pueden salir (los jugadores), para que los escriba bien.
Escribe en la salida una línea JSON: {"texto": ..., "segundos": ...}, o
{"largo": true, ...} si pasa de MAXIMO. No usa Django."""
import json
import sys

MAXIMO = 180  # segundos de audio
MUESTREO = 16000


def leer(ruta):
    """El audio (el ogg/opus de WhatsApp o lo que sea) en mono a 16 kHz."""
    import av
    import numpy as np

    trozos = []
    with av.open(ruta) as c:
        r = av.AudioResampler(format="flt", layout="mono", rate=MUESTREO)
        for f in c.decode(audio=0):
            trozos += [g.to_ndarray().reshape(-1) for g in r.resample(f)]
        trozos += [g.to_ndarray().reshape(-1) for g in (r.resample(None) or [])]
    return np.concatenate(trozos).astype(np.float32) if trozos else np.zeros(0, dtype=np.float32)


def main(ruta, idioma, modelo, pista=""):
    audio = leer(ruta)
    segundos = round(len(audio) / MUESTREO, 1)
    if segundos > MAXIMO:
        return {"largo": True, "segundos": segundos}
    if segundos < 0.3:
        return {"texto": "", "segundos": segundos}
    from faster_whisper import WhisperModel

    m = WhisperModel(modelo, device="cpu", compute_type="int8", cpu_threads=1)
    trozos, _ = m.transcribe(audio, language=idioma or None, initial_prompt=pista or None, beam_size=1,
                             vad_filter=True, condition_on_previous_text=False)
    return {"texto": " ".join(t.text.strip() for t in trozos).strip(), "segundos": segundos}


if __name__ == "__main__":
    print(json.dumps(main(*sys.argv[1:5]), ensure_ascii=False))
