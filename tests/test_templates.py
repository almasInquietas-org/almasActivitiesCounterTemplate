"""
Unit tests for api/templates.py HTML confirmation, form, and error renderers.
"""
from api import api_config as config
from api.templates import (
    render_callback_html,
    render_oauth_error,
    render_oauth_name_form,
    render_oauth_success,
)


def test_render_oauth_name_form_renders_inputs_errors_and_escapes_xss(monkeypatch):
    monkeypatch.setattr(config, "TITLE", "Club <Wave> & Co")
    html_out = render_oauth_name_form(
        athlete_id='i123"',
        club_id="club_&_more",
        name_token='tok_<1>',
        intervals_username="icu_<user>",
        athlete_name='"><script>alert(1)</script>',
        form_error="Invalid <b>name</b>",
    )

    assert "<!DOCTYPE html>" in html_out
    assert '<form method="POST" action="/oauth/name" class="name-form">' in html_out
    assert 'name="athlete_id" value="i123&quot;"' in html_out
    assert 'name="club_id" value="club_&amp;_more"' in html_out
    assert 'name="token" value="tok_&lt;1&gt;"' in html_out
    assert "icu_&lt;user&gt;" in html_out
    assert "Invalid &lt;b&gt;name&lt;/b&gt;" in html_out
    assert "<script>alert(1)</script>" not in html_out
    assert "Club &lt;Wave&gt; &amp; Co" in html_out


def test_render_oauth_success_handles_account_note_defaults_and_xss():
    same_name_html = render_oauth_success(
        athlete_name="lucia_icu",
        intervals_username="lucia_icu",
        club_id="almas",
    )
    assert "Welcome aboard, <strong>lucia_icu</strong>!" in same_name_html
    assert "(Intervals.icu:" not in same_name_html
    assert "<form" not in same_name_html

    distinct_name_html = render_oauth_success(
        athlete_name="Lucia <R>",
        intervals_username="lucia_icu",
        club_id="club_a",
    )
    assert "Welcome aboard, <strong>Lucia &lt;R&gt;</strong>!" in distinct_name_html
    assert "(Intervals.icu: <strong>lucia_icu</strong>)" in distinct_name_html

    fallback_html = render_oauth_success()
    assert "Welcome aboard, <strong>Athlete</strong>!" in fallback_html
    assert "club <strong>default</strong>" in fallback_html


def test_render_oauth_error_handles_default_message_and_xss():
    default_html = render_oauth_error()
    assert "Could Not Connect" in default_html
    assert "An unexpected error occurred during authorization." in default_html
    assert "tip-error" in default_html

    xss_html = render_oauth_error(error_msg='<img src=x onerror="alert(1)">')
    assert "&lt;img src=x onerror=&quot;alert(1)&quot;&gt;" in xss_html
    assert "<img " not in xss_html


def test_render_callback_html_delegates_to_dedicated_renderers():
    err_html = render_callback_html(success=False, error_msg="Denied", club_id="club_x")
    assert err_html == render_oauth_error(error_msg="Denied", club_id="club_x")

    form_html = render_callback_html(
        success=True,
        athlete_name="Alex",
        intervals_username="alex_icu",
        club_id="club_x",
        athlete_id="i99",
        name_token="tok",
        show_name_form=True,
        form_error="Too long",
    )
    assert form_html == render_oauth_name_form(
        athlete_id="i99",
        club_id="club_x",
        name_token="tok",
        intervals_username="alex_icu",
        athlete_name="Alex",
        form_error="Too long",
    )

    ok_html = render_callback_html(
        success=True,
        athlete_name="Alex",
        intervals_username="alex_icu",
        club_id="club_x",
    )
    assert ok_html == render_oauth_success(
        athlete_name="Alex",
        intervals_username="alex_icu",
        club_id="club_x",
    )
