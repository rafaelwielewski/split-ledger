import pytest
from django.core.management import call_command


@pytest.mark.django_db(transaction=True)
def test_demo_tells_the_whole_story_without_inconsistencies(capsys):
    call_command('demo')
    assert '3 accepted, 17 refused' in capsys.readouterr().out
