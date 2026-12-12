from sqlalchemy.engine import make_url

from app.config import Settings

SECRET = "x" * 32


def test_special_characters_in_password_survive_url_building():
    s = Settings(_env_file=None, jwt_secret=SECRET, db_host="db", db_password="Tester@2501/:#")
    url = s.sqlalchemy_url
    assert url.host == "db" and url.username == "app"
    assert url.password == "Tester@2501/:#"
    # Round-trips through the rendered string, i.e. properly escaped
    reparsed = make_url(url.render_as_string(hide_password=False))
    assert reparsed.host == "db" and reparsed.password == "Tester@2501/:#"


def test_falls_back_to_database_url():
    s = Settings(_env_file=None, jwt_secret=SECRET, database_url="sqlite://")
    assert s.sqlalchemy_url == "sqlite://"
