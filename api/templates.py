"""
templates.py - HTML rendering helpers for Intervals.icu OAuth confirmation pages.
"""
import html

from api import api_config as config

_OAUTH_PAGE_CSS = """    :root {
      --activum-teal: #62c0bb;
      --activum-teal-light: #82d0cc;
      --activum-teal-dark: #43aaa4;
      --activum-teal-glow: rgba(98, 192, 187, 0.25);
      --bg-primary: #f0f4f8;
      --bg-card: rgba(255, 255, 255, 0.92);
      --text-primary: #0f172a;
      --text-secondary: #475569;
      --text-muted: #94a3b8;
      --font-body: 'Inter', system-ui, -apple-system, sans-serif;
      --font-display: 'Racing Sans One', system-ui, sans-serif;
    }

    * {
      box-sizing: border-box;
      margin: 0;
      padding: 0;
    }

    body {
      font-family: var(--font-body);
      background-color: var(--bg-primary);
      background-image:
        radial-gradient(ellipse 60% 40% at 50% 0%, rgba(98, 192, 187, 0.18) 0%, transparent 70%),
        radial-gradient(ellipse 40% 30% at 85% 90%, rgba(67, 170, 164, 0.12) 0%, transparent 60%);
      color: var(--text-primary);
      min-height: 100vh;
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 24px;
    }

    .container {
      width: 100%;
      max-width: 520px;
    }

    .card {
      background: var(--bg-card);
      backdrop-filter: blur(12px);
      -webkit-backdrop-filter: blur(12px);
      border: 1px solid rgba(148, 163, 184, 0.25);
      border-radius: 24px;
      box-shadow: 0 12px 40px rgba(15, 23, 42, 0.08), 0 4px 12px rgba(98, 192, 187, 0.15);
      padding: 40px 32px;
      text-align: center;
    }

    .status-badge {
      display: inline-flex;
      align-items: center;
      gap: 8px;
      padding: 8px 18px;
      border-radius: 100px;
      font-size: 0.85rem;
      font-weight: 600;
      text-transform: uppercase;
      letter-spacing: 0.08em;
      margin-bottom: 24px;
    }

    .status-badge.success {
      background: linear-gradient(135deg, var(--activum-teal-dark), var(--activum-teal));
      color: #ffffff;
      box-shadow: 0 4px 14px var(--activum-teal-glow);
    }

    .status-badge.error {
      background: #ef4444;
      color: #ffffff;
      box-shadow: 0 4px 14px rgba(239, 68, 68, 0.25);
    }

    .icon {
      width: 18px;
      height: 18px;
    }

    h1 {
      font-family: var(--font-display);
      font-size: 2.2rem;
      line-height: 1.15;
      color: var(--text-primary);
      margin-bottom: 16px;
      letter-spacing: 0.01em;
    }

    .description {
      font-size: 1.05rem;
      line-height: 1.6;
      color: var(--text-secondary);
      margin-bottom: 28px;
    }

    .description strong {
      color: var(--text-primary);
    }

    .error-text {
      background: #fef2f2;
      border: 1px solid #fecaca;
      color: #991b1b;
      padding: 14px 18px;
      border-radius: 12px;
      font-size: 0.95rem;
    }

    .tip-card {
      background: rgba(240, 244, 248, 0.7);
      border: 1px solid rgba(148, 163, 184, 0.2);
      border-radius: 16px;
      padding: 20px;
      text-align: left;
      margin-top: 12px;
    }

    .tip-card.tip-error {
      background: #fffaf0;
      border-color: #feebc8;
    }

    .tip-title {
      font-size: 0.82rem;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      color: var(--text-secondary);
      margin-bottom: 8px;
    }

    .tip-body {
      font-size: 0.9rem;
      line-height: 1.5;
      color: var(--text-secondary);
    }

    .name-form {
      background: rgba(240, 244, 248, 0.7);
      border: 1px solid rgba(148, 163, 184, 0.25);
      border-radius: 16px;
      padding: 20px;
      text-align: left;
      margin-top: 12px;
      display: flex;
      flex-direction: column;
      gap: 12px;
    }

    .form-label {
      font-size: 0.85rem;
      font-weight: 600;
      color: var(--text-primary);
    }

    .form-input {
      width: 100%;
      padding: 12px 14px;
      border-radius: 12px;
      border: 1px solid rgba(148, 163, 184, 0.45);
      background: #ffffff;
      font-family: var(--font-body);
      font-size: 1rem;
      color: var(--text-primary);
      outline: none;
      transition: border-color 0.15s ease, box-shadow 0.15s ease;
    }

    .form-input:focus {
      border-color: var(--activum-teal-dark);
      box-shadow: 0 0 0 3px var(--activum-teal-glow);
    }

    .submit-btn {
      width: 100%;
      padding: 12px 18px;
      border: none;
      border-radius: 12px;
      background: linear-gradient(135deg, var(--activum-teal-dark), var(--activum-teal));
      color: #ffffff;
      font-family: var(--font-body);
      font-size: 1rem;
      font-weight: 600;
      cursor: pointer;
      box-shadow: 0 4px 14px var(--activum-teal-glow);
      transition: transform 0.1s ease, opacity 0.15s ease;
    }

    .submit-btn:hover {
      opacity: 0.95;
    }

    .submit-btn:active {
      transform: translateY(1px);
    }

    .footer {
      margin-top: 24px;
      font-size: 0.8rem;
      color: var(--text-muted);
    }"""

_SUCCESS_STATUS_BADGE = (
    '<div class="status-badge success">'
    '<svg class="icon" viewBox="0 0 20 20" fill="currentColor">'
    '<path fill-rule="evenodd" d="M16.707 5.293a1 1 0 010 1.414l-8 8a1 1 0 01-1.414 0l-4-4a1 1 0 011.414-1.414L8 12.586l7.293-7.293a1 1 0 011.414 0z" clip-rule="evenodd"/>'
    '</svg>'
    '<span>Connected</span>'
    '</div>'
)

_ERROR_STATUS_BADGE = (
    '<div class="status-badge error">'
    '<svg class="icon" viewBox="0 0 20 20" fill="currentColor">'
    '<path fill-rule="evenodd" d="M4.293 4.293a1 1 0 011.414 0L10 8.586l4.293-4.293a1 1 0 111.414 1.414L11.414 10l4.293 4.293a1 1 0 01-1.414 1.414L10 11.414l-4.293 4.293a1 1 0 01-1.414-1.414L8.586 10 4.293 5.707a1 1 0 010-1.414z" clip-rule="evenodd"/>'
    '</svg>'
    '<span>Registration Failed</span>'
    '</div>'
)


def _render_oauth_page(
    *,
    page_title: str,
    status_badge_html: str,
    headline: str,
    description_html: str,
    body_card_html: str,
) -> str:
    """Render the shared OAuth HTML shell with escaped brand title metadata."""
    safe_brand = html.escape((config.TITLE or "Activities Counter").strip() or "Activities Counter", quote=True)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{page_title} - {safe_brand}</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Racing+Sans+One&display=swap" rel="stylesheet">
  <style>
{_OAUTH_PAGE_CSS}
  </style>
</head>
<body>
  <div class="container">
    <div class="card">
      {status_badge_html}
      <h1>{headline}</h1>
      <div class="description">{description_html}</div>
      {body_card_html}
      <div class="footer">{safe_brand} &bull; Intervals.icu Activities Counter</div>
    </div>
  </div>
</body>
</html>"""


def render_oauth_name_form(
    *,
    athlete_id: str,
    club_id: str = "default",
    name_token: str = "",
    intervals_username: str = "",
    athlete_name: str = "",
    form_error: str = "",
) -> str:
    """Render the post-OAuth HTML page prompting the athlete for their display name."""
    safe_name = html.escape(athlete_name or "", quote=True)
    safe_username = html.escape(intervals_username or "", quote=True)
    safe_club = html.escape(club_id or "default", quote=True)
    safe_athlete_id = html.escape(athlete_id or "", quote=True)
    safe_token = html.escape(name_token or "", quote=True)
    safe_form_error = html.escape(form_error or "", quote=True)

    display_account = safe_username or safe_name or "Athlete"
    description = (
        f"Your Intervals.icu account (<strong>{display_account}</strong>) is now linked to club "
        f"<strong>{safe_club}</strong>.<br>"
        "Please enter your name below so teammates recognize you on the leaderboard."
    )
    form_error_html = (
        f'<div class="error-text" style="margin-bottom: 14px;">{safe_form_error}</div>'
        if safe_form_error
        else ""
    )
    body_card = (
        '<form method="POST" action="/oauth/name" class="name-form">'
        f"{form_error_html}"
        f'<input type="hidden" name="athlete_id" value="{safe_athlete_id}">'
        f'<input type="hidden" name="club_id" value="{safe_club}">'
        f'<input type="hidden" name="token" value="{safe_token}">'
        '<label for="athlete-name" class="form-label">Your Name</label>'
        '<input id="athlete-name" name="name" type="text" class="form-input" '
        f'value="{safe_name}" placeholder="e.g. Daniel Fernández" maxlength="80" required autocomplete="name">'
        '<button type="submit" class="submit-btn">Save Name</button>'
        "</form>"
    )
    return _render_oauth_page(
        page_title="Registration Successful",
        status_badge_html=_SUCCESS_STATUS_BADGE,
        headline="Registration Successful!",
        description_html=description,
        body_card_html=body_card,
    )


def render_oauth_success(
    *,
    athlete_name: str = "",
    intervals_username: str = "",
    club_id: str = "default",
) -> str:
    """Render the final OAuth registration confirmation page."""
    safe_name = html.escape(athlete_name or "", quote=True)
    safe_username = html.escape(intervals_username or "", quote=True)
    safe_club = html.escape(club_id or "default", quote=True)

    display_name = safe_name or safe_username or "Athlete"
    account_note = (
        f" (Intervals.icu: <strong>{safe_username}</strong>)"
        if safe_name and safe_username and safe_name != safe_username
        else ""
    )
    description = (
        f"Welcome aboard, <strong>{display_name}</strong>!<br>"
        f"Your Intervals.icu account{account_note} is now linked to club <strong>{safe_club}</strong>. "
        "Your uploaded activities will automatically sync to the dashboard."
    )
    tip_box = (
        '<div class="tip-card">'
        '<div class="tip-title">⚡ How it works</div>'
        '<p class="tip-body">'
        'Upload or sync your rides and runs to Intervals.icu from your GPS device '
        '(Garmin, Wahoo, Polar, Suunto, Coros). Activities are automatically recorded '
        'on the team challenge board.'
        '</p>'
        '</div>'
    )
    return _render_oauth_page(
        page_title="Registration Successful",
        status_badge_html=_SUCCESS_STATUS_BADGE,
        headline="Registration Successful!",
        description_html=description,
        body_card_html=tip_box,
    )


def render_oauth_error(
    *,
    error_msg: str = "",
    club_id: str = "default",
) -> str:
    """Render the sanitized OAuth error HTML page."""
    del club_id  # Preserved in signature for caller symmetry
    safe_error = html.escape(error_msg or "An unexpected error occurred during authorization.", quote=True)
    description = f'<div class="error-text">{safe_error}</div>'
    tip_box = (
        '<div class="tip-card tip-error">'
        '<div class="tip-title">What should I do?</div>'
        '<p class="tip-body">'
        'Please request a fresh registration link from your club administrator or '
        'try authorizing the application again.'
        '</p>'
        '</div>'
    )
    return _render_oauth_page(
        page_title="Registration Failed",
        status_badge_html=_ERROR_STATUS_BADGE,
        headline="Could Not Connect",
        description_html=description,
        body_card_html=tip_box,
    )


def render_callback_html(
    success: bool,
    athlete_name: str = "",
    club_id: str = "",
    error_msg: str = "",
    intervals_username: str = "",
    athlete_id: str = "",
    name_token: str = "",
    show_name_form: bool = False,
    form_error: str = "",
) -> str:
    """
    Backward-compatible facade delegating to the dedicated OAuth template renderers.
    """
    if not success:
        return render_oauth_error(error_msg=error_msg, club_id=club_id)
    if show_name_form:
        return render_oauth_name_form(
            athlete_id=athlete_id,
            club_id=club_id,
            name_token=name_token,
            intervals_username=intervals_username,
            athlete_name=athlete_name,
            form_error=form_error,
        )
    return render_oauth_success(
        athlete_name=athlete_name,
        intervals_username=intervals_username,
        club_id=club_id,
    )
