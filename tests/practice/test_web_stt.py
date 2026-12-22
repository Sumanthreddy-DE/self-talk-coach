from self_talk_coach.conversation.stt import DEEPGRAM_URL, DeepgramTranscriber


def test_webm_then_default_wav_requests_are_independent():
    requests = []

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {'results': {'channels': [{'alternatives': [{'transcript': 'ok'}]}]}}

    def post(url, **kwargs):
        requests.append((url, kwargs))
        return Response()

    transcriber = DeepgramTranscriber('fake', post=post)
    assert transcriber.transcribe(b'voice', language='en', content_type='audio/webm').model.endswith(':en')
    assert transcriber.transcribe(b'wave').model == 'deepgram:nova-3:de'
    assert requests[0][1]['params']['language'] == 'en'
    assert requests[0][1]['headers']['Content-Type'] == 'audio/webm'
    assert requests[1] == (DEEPGRAM_URL, {
        'params': {'language': 'de', 'model': 'nova-3', 'punctuate': 'true',
                   'smart_format': 'false', 'mip_opt_out': 'true'},
        'data': b'wave', 'timeout': 30.0,
        'headers': {'Authorization': 'Token fake', 'Content-Type': 'audio/wav'},
    })
