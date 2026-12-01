"""F12-h S2.9: the legal pages need no backend change.

`spa_bp` already answers the extension-less client routes `/riftbound/app/legal/*` with `index.html`, to
anonymous callers, without a cookie, and serves the font licence files of the build as real files.
These tests pin that existing behaviour (no Flask rule was added; `tests/test_authz_matrix.py` classifies
Flask rules only).
"""
import pytest

OFL = 'SIL OPEN FONT LICENSE Version 1.1\n'


@pytest.fixture
def legal_client(spa_app, spa_dist):
    (spa_dist / 'licenses').mkdir()
    (spa_dist / 'licenses' / 'OFL-Manrope.txt').write_text(OFL, encoding='utf-8')
    return spa_app.test_client()


@pytest.mark.parametrize('path', ['/riftbound/app/legal', '/riftbound/app/legal/privacy',
                                  '/riftbound/app/legal/terms', '/riftbound/app/legal/about'])
def test_legal_routes_are_the_app_document_for_anyone(legal_client, path):
    response = legal_client.get(path)
    assert response.status_code == 200
    assert response.mimetype == 'text/html'
    assert 'Set-Cookie' not in response.headers


def test_the_font_licence_is_a_real_file_of_the_build(legal_client):
    response = legal_client.get('/riftbound/app/licenses/OFL-Manrope.txt')
    assert response.status_code == 200
    assert response.get_data(as_text=True) == OFL
    assert 'Set-Cookie' not in response.headers
    assert legal_client.get('/riftbound/app/licenses/missing.txt').status_code == 404
