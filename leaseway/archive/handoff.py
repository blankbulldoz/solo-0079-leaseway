from leaseway.archive.encoding import digest
from leaseway.errors import Invalid
from leaseway.insight.comparison import compare
from leaseway.recording.document import load_recording
from leaseway.recording.fields import integer, object_of


def package(recording, patch):
    return packet_for(recording, compare(recording, patch))


def packet_for(recording, result):
    source = recording.as_dict()
    body = {'format': 1, 'recording': source, 'recording_id': digest(source),
            'patch': result['patch'], 'result_id': digest(result)}
    return {**body, 'content_id': digest(body)}


def verify(raw):
    names = ('format', 'recording', 'recording_id', 'patch', 'result_id', 'content_id')
    object_of(raw, '交接凭据', names)
    integer(raw['format'], '凭据格式', 1, 1)
    recording = load_recording(raw['recording'])
    result = compare(recording, raw['patch'])
    expected = packet_for(recording, result)
    if digest(expected) != digest(raw):
        raise Invalid('交接凭据与规范录制、补丁或重算结果不符')
    return {'verified': True, 'content_id': expected['content_id'],
            'recording_id': expected['recording_id'], 'result_id': expected['result_id'],
            'comparison': result}
