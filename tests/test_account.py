from unittest.mock import Mock

import pytest

from tools import aws_demo


@pytest.mark.parametrize("expected", ["", "invalid", "12345678901", "1234567890123"])
def test_malformed_account(monkeypatch, expected):
    monkeypatch.setenv("EXPECTED_ACCOUNT_ID", expected)
    mock = Mock()
    monkeypatch.setattr(aws_demo, "aws", mock)
    with pytest.raises(SystemExit, match="12 digits"):
        aws_demo.check_account()
    mock.assert_not_called()


def test_wrong_account(monkeypatch):
    monkeypatch.setenv("EXPECTED_ACCOUNT_ID", "001122334455")
    mock = Mock(return_value={"Account": "123456789012"})
    monkeypatch.setattr(aws_demo, "aws", mock)
    with pytest.raises(SystemExit, match="account mismatch"):
        aws_demo.check_account()
    mock.assert_called_once_with("sts", "get-caller-identity")


def test_matching_account(monkeypatch):
    monkeypatch.setenv("EXPECTED_ACCOUNT_ID", "001122334455")
    mock = Mock(return_value={"Account": "001122334455"})
    monkeypatch.setattr(aws_demo, "aws", mock)
    aws_demo.check_account()
    mock.assert_called_once_with("sts", "get-caller-identity")
