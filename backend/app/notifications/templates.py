"""Escaped, mobile-friendly HTML and plaintext email templates for M8 notifications."""

from html import escape
from typing import Any
from urllib.parse import urlparse

from app.core.config import Settings
from app.db.models.notification import Notification
from app.db.models.user import User


def sanitize_http_url(raw_url: str | None) -> str | None:
    """Return raw_url only when scheme is http or https with a valid host."""
    if not raw_url:
        return None
    stripped = raw_url.strip()
    if not stripped:
        return None
    parsed = urlparse(stripped)
    if parsed.scheme.lower() in {"http", "https"} and bool(parsed.netloc):
        return stripped
    return None


def _first_name(full_name: str) -> str:
    cleaned = full_name.strip()
    if not cleaned:
        return "there"
    return cleaned.split()[0]


def _render_email_shell(
    *,
    title: str,
    greeting: str,
    intro: str,
    body_html: str,
    cta_label: str,
    cta_url: str,
    settings_url: str,
    unsubscribe_url: str | None = None,
) -> str:
    font_stack = "-apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif"
    card_style = (
        "max-width:560px; margin:0 auto; background:#FFFFFF; "
        "border:1px solid #E6E8EF; border-radius:12px; padding:24px;"
    )
    btn_style = (
        "display:inline-block; background:#4F46E5; color:#FFFFFF; text-decoration:none; "
        "padding:10px 18px; border-radius:8px; font-size:14px; font-weight:500;"
    )
    unsub_html = (
        f' · <a href="{escape(unsubscribe_url, quote=True)}" style="color:#4F46E5;">Unsubscribe</a>'
        if unsubscribe_url
        else ""
    )
    return (
        "<!doctype html><html>"
        f'<body style="font-family:{font_stack}; background:#FAFAFB; color:#0F1222; '
        'margin:0; padding:24px;">'
        f'<div style="{card_style}">'
        '<p style="font-size:12px; font-weight:600; color:#4F46E5; '
        'letter-spacing:0.04em; text-transform:uppercase; margin:0 0 8px;">GetSwydd</p>'
        f'<h1 style="font-size:18px; font-weight:600; margin:0 0 10px;">{escape(title)}</h1>'
        '<p style="font-size:14px; color:#5B6178; line-height:1.5; margin:0 0 16px;">'
        f"{escape(greeting)}, {escape(intro)}</p>"
        f"{body_html}"
        '<div style="margin:20px 0 18px;">'
        f'<a href="{escape(cta_url, quote=True)}" style="{btn_style}">'
        f"{escape(cta_label)}</a></div>"
        '<p style="font-size:12px; color:#5B6178; border-top:1px solid #E6E8EF; '
        'padding-top:14px; margin:0;">'
        "You are receiving this alert based on your GetSwydd preferences. "
        f'<a href="{escape(settings_url, quote=True)}" style="color:#4F46E5;">'
        f"Manage notification settings</a>{unsub_html}.</p>"
        "</div></body></html>"
    )


def _format_location(payload: dict[str, Any]) -> str:
    loc = str(payload.get("location") or "").strip()
    is_remote = bool(payload.get("is_remote"))
    if loc and is_remote:
        return f"{loc} (Remote ok)"
    if loc:
        return loc
    if is_remote:
        return "Remote (India eligible)"
    return "India"


def render_notification_email(
    notification: Notification,
    user: User,
    *,
    settings: Settings,
    unsubscribe_url: str | None = None,
) -> tuple[str, str, str]:
    """Render (subject, text_body, html_body) safely with escaped payload strings."""
    base_url = settings.next_public_app_url.rstrip("/")
    settings_url = f"{base_url}/settings"
    payload = dict(notification.payload_json or {})
    first = _first_name(user.full_name)
    footer_unsub_txt = f"\nUnsubscribe: {unsubscribe_url}" if unsubscribe_url else ""

    if notification.kind == "new_strong_match":
        title = str(payload.get("title") or "New role match")
        company = str(payload.get("company") or "Company")
        score = int(round(float(payload.get("final_score") or 0)))
        loc_text = _format_location(payload)
        reasons = [str(r) for r in (payload.get("reasons") or [])[:2] if str(r).strip()]
        deadline = str(payload.get("deadline") or "").strip() or None
        detail_url = (
            f"{base_url}/jobs/{notification.job_id}"
            if notification.job_id
            else f"{base_url}/dashboard"
        )
        apply_url = sanitize_http_url(
            str(payload.get("apply_url")) if payload.get("apply_url") else None
        )

        subject = f"Strong match ({score}%): {title} at {company}"
        reason_lines_txt = (
            "\n".join(f"- {r}" for r in reasons) or "- Matches your confirmed skills."
        )
        deadline_line_txt = f"\nDeadline: {deadline}" if deadline else ""
        apply_line_txt = f"\nApply directly: {apply_url}" if apply_url else ""
        text_body = (
            f"Hi {first},\n\n"
            f"We found a strong match for your profile:\n"
            f"{title} — {company} ({loc_text})\n"
            f"Match score: {score}%{deadline_line_txt}\n\n"
            f"Why it fits:\n{reason_lines_txt}\n\n"
            f"View details: {detail_url}{apply_line_txt}\n\n"
            f"Manage notification settings: {settings_url}{footer_unsub_txt}\n"
        )

        reason_items_html = "".join(
            f'<li style="margin:0 0 6px;">{escape(r)}</li>'
            for r in (reasons or ["Matches your profile."])
        )
        deadline_html = (
            f'<p style="font-size:13px; color:#B45309; margin:8px 0 0;">'
            f"Stated deadline: {escape(deadline)}</p>"
            if deadline
            else ""
        )
        body_html = (
            '<div style="background:#F5F7FA; border-radius:8px; padding:14px 16px;">'
            f'<p style="font-size:15px; font-weight:600; margin:0 0 4px;">{escape(title)}</p>'
            f'<p style="font-size:13px; color:#5B6178; margin:0;">'
            f"{escape(company)} · {escape(loc_text)} · {score}% fit</p>"
            f"{deadline_html}"
            '<ul style="font-size:13px; color:#0F1222; padding-left:18px; margin:12px 0 0;">'
            f"{reason_items_html}</ul></div>"
        )
        html_body = _render_email_shell(
            title=subject,
            greeting=f"Hi {first}",
            intro="here is a new strong opportunity matching your confirmed profile:",
            body_html=body_html,
            cta_label="View match details",
            cta_url=detail_url,
            settings_url=settings_url,
            unsubscribe_url=unsubscribe_url,
        )
        return subject, text_body, html_body

    if notification.kind == "saved_search_match":
        title = str(payload.get("title") or "New matching job")
        company = str(payload.get("company") or "Company")
        search_name = str(payload.get("search_name") or "Saved search")
        raw_score = payload.get("final_score")
        score_text = (
            f"{int(round(float(raw_score)))}% fit" if raw_score is not None else "New match"
        )
        loc_text = _format_location(payload)
        reasons = [str(r) for r in (payload.get("reasons") or [])[:2] if str(r).strip()]
        detail_url = (
            f"{base_url}/jobs/{notification.job_id}"
            if notification.job_id
            else f"{base_url}/search"
        )
        apply_url = sanitize_http_url(
            str(payload.get("apply_url")) if payload.get("apply_url") else None
        )

        subject = f"Saved search alert ({search_name}): {title} at {company}"
        reason_lines_txt = (
            "\n".join(f"- {r}" for r in reasons) or "- Matches your saved search criteria."
        )
        apply_line_txt = f"\nApply directly: {apply_url}" if apply_url else ""
        text_body = (
            f"Hi {first},\n\n"
            f'A new opportunity matched your saved search "{search_name}":\n'
            f"{title} — {company} ({loc_text}, {score_text})\n\n"
            f"Why it fits:\n{reason_lines_txt}\n\n"
            f"View details: {detail_url}{apply_line_txt}\n\n"
            f"Manage notification settings: {settings_url}{footer_unsub_txt}\n"
        )
        reason_items_html = "".join(
            f'<li style="margin:0 0 6px;">{escape(r)}</li>'
            for r in (reasons or ["Matches your saved search filters."])
        )
        body_html = (
            '<div style="background:#F5F7FA; border-radius:8px; padding:14px 16px;">'
            f'<p style="font-size:12px; font-weight:600; color:#277ea3; margin:0 0 6px;">'
            f"Saved search: {escape(search_name)}</p>"
            f'<p style="font-size:15px; font-weight:600; margin:0 0 4px;">{escape(title)}</p>'
            f'<p style="font-size:13px; color:#5B6178; margin:0;">'
            f"{escape(company)} · {escape(loc_text)} · {escape(score_text)}</p>"
            '<ul style="font-size:13px; color:#0F1222; padding-left:18px; margin:12px 0 0;">'
            f"{reason_items_html}</ul></div>"
        )
        html_body = _render_email_shell(
            title=subject,
            greeting=f"Hi {first}",
            intro=f'a new opening matched your saved search "{search_name}":',
            body_html=body_html,
            cta_label="View opportunity",
            cta_url=detail_url,
            settings_url=settings_url,
            unsubscribe_url=unsubscribe_url,
        )
        return subject, text_body, html_body

    if notification.kind == "deadline_reminder":
        title = str(payload.get("title") or "Saved opportunity")
        company = str(payload.get("company") or "Company")
        deadline = str(payload.get("deadline") or "")
        days_left = int(payload.get("days_left") or 0)
        day_label = f"{days_left} day" if days_left == 1 else f"{days_left} days"
        loc_text = _format_location(payload)
        detail_url = (
            f"{base_url}/jobs/{notification.job_id}" if notification.job_id else f"{base_url}/saved"
        )
        apply_url = sanitize_http_url(
            str(payload.get("apply_url")) if payload.get("apply_url") else None
        )

        subject = f"Deadline in {day_label}: {title} at {company}"
        apply_line_txt = f"\nApply directly: {apply_url}" if apply_url else ""
        text_body = (
            f"Hi {first},\n\n"
            f"Reminder: the application deadline for {title} at {company} ({loc_text}) "
            f"is on {deadline} ({day_label} left).\n\n"
            f"View details: {detail_url}{apply_line_txt}\n\n"
            f"Manage notification settings: {settings_url}{footer_unsub_txt}\n"
        )
        body_html = (
            '<div style="background:#FFFBEB; border:1px solid #FDE68A; '
            'border-radius:8px; padding:14px 16px;">'
            f'<p style="font-size:15px; font-weight:600; margin:0 0 4px;">{escape(title)}</p>'
            f'<p style="font-size:13px; color:#5B6178; margin:0 0 8px;">'
            f"{escape(company)} · {escape(loc_text)}</p>"
            f'<p style="font-size:13px; font-weight:600; color:#B45309; margin:0;">'
            f"Deadline: {escape(deadline)} ({escape(day_label)} remaining)</p></div>"
        )
        html_body = _render_email_shell(
            title=subject,
            greeting=f"Hi {first}",
            intro="an upcoming application deadline needs your attention:",
            body_html=body_html,
            cta_label="Review & apply",
            cta_url=apply_url or detail_url,
            settings_url=settings_url,
            unsubscribe_url=unsubscribe_url,
        )
        return subject, text_body, html_body

    if notification.kind == "application_followup":
        title = str(payload.get("title") or "Applied role")
        company = str(payload.get("company") or "Company")
        days_since = int(payload.get("days_since_applied") or 7)
        tracker_url = f"{base_url}/tracker"
        detail_url = (
            f"{base_url}/jobs/{notification.job_id}" if notification.job_id else tracker_url
        )
        loc_text = _format_location(payload)

        subject = f"Follow-up reminder ({days_since}d): {title} at {company}"
        text_body = (
            f"Hi {first},\n\n"
            f"It has been {days_since} days since you moved {title} at {company} ({loc_text}) "
            f"to Applied, and it is still waiting in Applied.\n\n"
            f"Consider sending a polite follow-up or updating its stage on your tracker: "
            f"{tracker_url}\n"
            f"Opportunity details: {detail_url}\n\n"
            f"Manage notification settings: {settings_url}{footer_unsub_txt}\n"
        )
        body_html = (
            '<div style="background:#F5F7FA; border-radius:8px; padding:14px 16px;">'
            f'<p style="font-size:15px; font-weight:600; margin:0 0 4px;">{escape(title)}</p>'
            f'<p style="font-size:13px; color:#5B6178; margin:0 0 8px;">'
            f"{escape(company)} · {escape(loc_text)}</p>"
            f'<p style="font-size:13px; color:#0F1222; margin:0;">'
            f"Moved to <strong>Applied</strong> {days_since} days ago with no stage update yet."
            "</p></div>"
        )
        html_body = _render_email_shell(
            title=subject,
            greeting=f"Hi {first}",
            intro="time for an application follow-up check-in:",
            body_html=body_html,
            cta_label="Open Application Tracker",
            cta_url=tracker_url,
            settings_url=settings_url,
            unsubscribe_url=unsubscribe_url,
        )
        return subject, text_body, html_body

    # daily_digest (fallback generic formatting if unknown)
    new_matches = list(payload.get("matches") or [])
    upcoming = list(payload.get("deadlines") or [])
    new_count = int(payload.get("new_matches_count") or len(new_matches))
    deadline_count = int(payload.get("upcoming_deadlines_count") or len(upcoming))
    dashboard_url = f"{base_url}/dashboard"

    parts: list[str] = []
    if new_count:
        parts.append(f"{new_count} match" + ("es" if new_count != 1 else ""))
    if deadline_count:
        parts.append(f"{deadline_count} deadline" + ("s" if deadline_count != 1 else ""))
    summary_phrase = ", ".join(parts) if parts else "updates"
    subject = f"Your GetSwydd daily digest: {summary_phrase}"

    txt_sections: list[str] = [f"Hi {first},\n", "Here is today's summary from GetSwydd:\n"]
    html_blocks: list[str] = []

    if new_matches:
        txt_sections.append("Top new matches:")
        items_html: list[str] = []
        for item in new_matches:
            j_title = str(item.get("title") or "Role")
            j_comp = str(item.get("company") or "Company")
            j_score = int(round(float(item.get("final_score") or 0)))
            j_id = item.get("job_id")
            j_url = f"{base_url}/jobs/{j_id}" if j_id else dashboard_url
            txt_sections.append(f"- {j_title} at {j_comp} ({j_score}% fit) -> {j_url}")
            items_html.append(
                '<li style="margin:0 0 8px;">'
                f'<a href="{escape(j_url, quote=True)}" style="color:#0F1222; '
                f'font-weight:600; text-decoration:none;">{escape(j_title)}</a>'
                f' <span style="color:#5B6178;">at {escape(j_comp)} ({j_score}% fit)</span>'
                "</li>"
            )
        html_blocks.append(
            '<p style="font-size:13px; font-weight:600; margin:0 0 8px;">New strong matches</p>'
            f'<ul style="font-size:13px; padding-left:18px; margin:0 0 14px;">'
            f"{''.join(items_html)}</ul>"
        )

    if upcoming:
        txt_sections.append("\nUpcoming deadlines:")
        d_html: list[str] = []
        for item in upcoming:
            j_title = str(item.get("title") or "Role")
            j_comp = str(item.get("company") or "Company")
            j_dl = str(item.get("deadline") or "")
            j_days = int(item.get("days_left") or 0)
            j_id = item.get("job_id")
            j_url = f"{base_url}/jobs/{j_id}" if j_id else dashboard_url
            txt_sections.append(f"- {j_title} at {j_comp} — due {j_dl} ({j_days}d)")
            d_html.append(
                '<li style="margin:0 0 8px;">'
                f'<a href="{escape(j_url, quote=True)}" style="color:#0F1222; '
                f'font-weight:600; text-decoration:none;">{escape(j_title)}</a>'
                f' <span style="color:#B45309;">at {escape(j_comp)} · due {escape(j_dl)} '
                f"({j_days}d)</span></li>"
            )
        html_blocks.append(
            '<p style="font-size:13px; font-weight:600; margin:0 0 8px;">Upcoming deadlines</p>'
            f'<ul style="font-size:13px; padding-left:18px; margin:0;">{"".join(d_html)}</ul>'
        )

    txt_sections.append(f"\nOpen dashboard: {dashboard_url}")
    txt_sections.append(f"Manage notification settings: {settings_url}{footer_unsub_txt}\n")
    text_body = "\n".join(txt_sections)

    body_html = (
        '<div style="background:#F5F7FA; border-radius:8px; padding:14px 16px;">'
        f"{''.join(html_blocks)}</div>"
    )
    html_body = _render_email_shell(
        title=subject,
        greeting=f"Hi {first}",
        intro="here are today's un-notified matches and upcoming deadlines:",
        body_html=body_html,
        cta_label="Open GetSwydd dashboard",
        cta_url=dashboard_url,
        settings_url=settings_url,
        unsubscribe_url=unsubscribe_url,
    )
    return subject, text_body, html_body
