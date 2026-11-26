import csv
from hashlib import sha256
from pathlib import Path

from backend.import_data import audit_extra, dictionary_rows


def test_curated_dictionary():
    allowed, solutions, summary = dictionary_rows(Path('data/curated_words.csv'))
    assert len(allowed) == 55 and len(solutions) == 50
    assert summary['invalid_words'] == summary['duplicates'] == 0
    assert all(word in allowed for word, _, _ in solutions)
    assert {level for _, _, level in solutions} == {1,2,3,4,5}
    assert all(sum(level == n for _,_,level in solutions) == 10 for n in range(1,6))


def test_extra_audit_mapping_and_conflicts(tmp_path):
    path = tmp_path / 'source.csv'
    with path.open('w', encoding='utf-8', newline='') as file:
        writer = csv.writer(file)
        writer.writerow(['Username','Game','Trial','processed','target'])
        writer.writerow(['u','1','1', "['🟩🟩🟩🟩🟩']",'APPLE'])
        writer.writerow(['u','1','2', "['⬜⬜⬜⬜⬜', '🟩🟩🟩🟩🟩']",'APPLE'])
        writer.writerow(['v','2','7','bad','banana'])
        writer.writerow(['v','3','0','', ''])
    result = audit_extra(path)
    assert result['rows'] == 4 and result['distinct_user_game'] == 3
    assert result['duplicate_rate'] == .25
    assert result['conflicting_user_game_pairs'] == 1
    assert result['invalid_targets_after_lowercase'] == 2
    assert result['invalid_trial'] == 1
    assert result['feedback_format_flags'] == 2
    assert result['trial_feedback_inconsistencies'] == 0
    assert result['mapping']['processed'] == 'feedback_raw'


def test_download_resumes_contiguous_prefix(tmp_path, monkeypatch):
    import backend.import_data as importer
    content = b'abcdef'
    monkeypatch.setattr(importer, 'EXTRA_SIZE', len(content))
    monkeypatch.setattr(importer, 'EXTRA_SHA256', sha256(content).hexdigest())
    class Response:
        status = 206
        headers = {'Content-Range':'bytes 3-5/6'}
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def read(self, limit):
            return b'def'
    def open_range(request, **kwargs):
        assert request.headers['Range'] == 'bytes=3-5'
        return Response()
    monkeypatch.setattr(importer.urllib.request, 'urlopen', open_range)
    path = tmp_path / 'source.csv'
    path.write_bytes(b'abc')
    assert importer.download_extra(path)['sha256'] == sha256(content).hexdigest()
    assert path.read_bytes() == content


def test_sorted_audit_matches_disk_counter(tmp_path):
    path = tmp_path / 'source.csv'
    with path.open('w', encoding='utf-8', newline='') as file:
        writer = csv.writer(file)
        writer.writerow(['Username','Game','Trial','processed_text','target'])
        for user, game in [('0','1'),('0','1'),('0','2'),('1','3')]:
            writer.writerow([user,game,'1',"['🟩🟩🟩🟩🟩']",'APPLE'])
    assert audit_extra(path, sorted_users=True) == audit_extra(path)
    with path.open('a', encoding='utf-8', newline='') as file:
        csv.writer(file).writerow(['0','4','1',"['🟩🟩🟩🟩🟩']",'APPLE'])
    import pytest
    with pytest.raises(ValueError, match='ordering failed'):
        audit_extra(path, sorted_users=True)
