import time

from tests.conftest import CSV, PDF, create_project, make_xlsx, upload


def test_two_users_cannot_cross_access(two_users):
    a, b = two_users
    pa = create_project(a, 'Alice project'); pb = create_project(b, 'Bob project')
    sa = upload(a, pa['id'], 'model.xlsx', make_xlsx()).json()
    sb = upload(b, pb['id'], 'model.xlsx', make_xlsx()).json()
    ra = a.post(f"/api/projects/{pa['id']}/runs", json={'type': 'selftest', 'params': {'values': [1, 1]}}).json()

    # lists are scoped
    assert [p['id'] for p in a.get('/api/projects').json()] == [pa['id']]
    assert [p['id'] for p in b.get('/api/projects').json()] == [pb['id']]
    # B cannot read, modify, delete, list sources of, download from, or run in A's project: all 404, no details leaked
    for r in [b.get(f"/api/projects/{pa['id']}"), b.patch(f"/api/projects/{pa['id']}", json={'name': 'pwned'}),
              b.delete(f"/api/projects/{pa['id']}"), b.get(f"/api/projects/{pa['id']}/sources"),
              b.get(f"/api/projects/{pa['id']}/sources/{sa['document']['id']}/download"),
              upload(b, pa['id'], 'x.xlsx', make_xlsx()),
              b.get(f"/api/projects/{pa['id']}/runs"), b.get(f"/api/projects/{pa['id']}/runs/{ra['id']}"),
              b.post(f"/api/projects/{pa['id']}/runs", json={'type': 'selftest'}),
              # B uses its OWN project id with A's source / run id: still not found
              b.get(f"/api/projects/{pb['id']}/sources/{sa['document']['id']}/download"),
              b.get(f"/api/projects/{pb['id']}/runs/{ra['id']}")]:
        assert r.status_code == 404, (r.request.url, r.status_code)
        assert 'Alice' not in r.text and sa['document']['sha256'] not in r.text
    assert a.get(f"/api/projects/{pa['id']}").json()['name'] == 'Alice project'


def test_impersonation_via_parameters_is_impossible(two_users):
    a, b = two_users
    me_a = a.get('/api/auth/me').json()['id']
    r = b.post('/api/projects', json={'name': 'sneaky', 'user_id': me_a})
    assert r.status_code == 422                              # extra fields are rejected, never trusted
    r = b.get('/api/projects', params={'user_id': me_a})
    assert r.json() == []                                    # query params ignored; scope comes from the session only


def test_both_users_work_independently(two_users):
    a, b = two_users
    pa, pb = create_project(a), create_project(b)
    for c, p in ((a, pa), (b, pb)):
        assert upload(c, p['id'], 'model.xlsx', make_xlsx()).status_code == 201
        assert upload(c, p['id'], 'rfs.pdf', PDF, 'tender_document').status_code == 201
        assert upload(c, p['id'], 'history.csv', CSV, 'auction_data').status_code == 201
        assert len(c.get(f"/api/projects/{p['id']}/sources").json()) == 3
    # downloads return each user's own bytes
    sa = a.get(f"/api/projects/{pa['id']}/sources").json()[0]
    assert a.get(f"/api/projects/{pa['id']}/sources/{sa['document']['id']}/download").content == make_xlsx()


def test_storage_paths_are_isolated_per_user(two_users, env):
    a, b = two_users
    pa, pb = create_project(a), create_project(b)
    upload(a, pa['id'], 'a.xlsx', make_xlsx()); upload(b, pb['id'], 'b.xlsx', make_xlsx())
    ua, ub = a.get('/api/auth/me').json()['id'], b.get('/api/auth/me').json()['id']
    files_a = list((env / 'users' / ua).rglob('*.xlsx')); files_b = list((env / 'users' / ub).rglob('*.xlsx'))
    assert len(files_a) == 1 and len(files_b) == 1
    assert pa['id'] in str(files_a[0]) and pb['id'] in str(files_b[0])
