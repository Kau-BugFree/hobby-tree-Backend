"""Rate-limit probe through the real BE multipart endpoint, using a generated silent WAV."""
import io
import json
import time
import urllib.error
import urllib.request
import wave

from driver import BASE, OPENER, RESULTS, sessions, token


def multipart():
    audio = io.BytesIO()
    with wave.open(audio, 'wb') as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(b'\x00\x00' * 1600)
    boundary = 'TEST_ONLY_load464_boundary'
    data = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="synthetic.wav"\r\n'
            'Content-Type: audio/wav\r\n\r\n').encode()
    return boundary, data + audio.getvalue() + f'\r\n--{boundary}--\r\n'.encode()


def main():
    started = time.monotonic()
    statuses = []
    report = {'fixture': 'TEST_ONLY_load464', 'probe': 'stt-rate10',
              'statuses': statuses, 'passed': False}
    try:
        sessions()
        boundary, body = multipart()
        for number in range(11):
            req = urllib.request.Request(BASE + '/api/v1/coach/transcribe', body,
                {'Content-Type': 'multipart/form-data; boundary=' + boundary,
                 'Authorization': 'Bearer ' + token(810020)}, method='POST')
            try:
                with OPENER.open(req, timeout=5) as response:
                    status = response.status
                    result = json.load(response)
            except urllib.error.HTTPError as failure:
                status, result = failure.code, json.loads(failure.read())
            statuses.append(status)
            expected = 200 if number < 10 else 429
            if status != expected or (number < 10 and not result.get('result', {}).get('text')):
                break
        report['passed'] = statuses == [200] * 10 + [429] and time.monotonic() - started < 60
    except Exception as failure:
        report['executionFailure'] = type(failure).__name__
    finally:
        RESULTS.mkdir(exist_ok=True)
        (RESULTS / f'{time.time_ns()}-stt.json').write_text(json.dumps(report, indent=2))
    print(json.dumps(report))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
