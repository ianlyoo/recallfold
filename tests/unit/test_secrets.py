from recallfold import secrets

# fake secrets are assembled at run time, so no secret-shaped literal sits in the repository
AWS = "AKIA" + "Q" * 16
GH = "ghp" + "_" + "a1B2" * 9


def test_known_shapes_are_found():
    assert secrets.find(f"the key is {AWS}") == ["aws_access_key"]
    assert "github_token" in secrets.find(GH)
    assert secrets.find("db_password = " + '"' + "hunter2hunter2" + '"') == ["assigned_secret"]
    assert secrets.find("https://user:" + "pa55word" + "@db.example.com") == ["url_credentials"]


def test_references_and_prose_pass():
    assert secrets.find("api_key = $OPENAI_API_KEY") == []
    assert secrets.find('password: "<your password>"') == []
    assert secrets.find("The token budget is 512 per chunk") == []
    assert secrets.find("배포 키는 환경 변수 DEPLOY_KEY 에 있다") == []


def test_flagged_lines_name_line_numbers():
    assert secrets.flagged_lines(f"ok\nkey {AWS}\nok") == [(2, ["aws_access_key"])]
