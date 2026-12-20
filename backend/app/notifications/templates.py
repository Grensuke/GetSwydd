"""Escaped, localized, mobile-friendly HTML and plaintext email templates for notifications."""

from html import escape
from urllib.parse import urlparse

from app.core.config import Settings
from app.core.i18n import (
    NOTIFICATION_EMAIL_STRINGS,
    UiLang,
    format_days_phrase,
    format_location_i18n,
    normalize_ui_lang,
)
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
    lang: UiLang,
    title: str,
    greeting: str,
    intro: str,
    body_html: str,
    cta_label: str,
    cta_url: str,
    settings_url: str,
    unsubscribe_url: str | None = None,
) -> str:
    copy = NOTIFICATION_EMAIL_STRINGS[lang]
    font_stack = (
        "'Noto Sans Telugu', 'Noto Sans Devanagari', -apple-system, "
        "BlinkMacSystemFont, 'Segoe UI', sans-serif"
    )
    card_style = (
        "max-width:560px; margin:0 auto; background:#FFFFFF; "
        "border:1px solid #E6E8EF; border-radius:12px; padding:24px;"
    )
    btn_style = (
        "display:inline-block; background:#183F60; color:#FFFFFF; text-decoration:none; "
        "padding:10px 18px; border-radius:8px; font-size:14px; font-weight:500;"
    )
    unsub_html = (
        f' · <a href="{escape(unsubscribe_url, quote=True)}" style="color:#183F60;">'
        f"{escape(copy['unsubscribe'])}</a>"
        if unsubscribe_url
        else ""
    )
    return (
        f'<!doctype html><html lang="{lang}">'
        f'<body style="font-family:{font_stack}; background:#FAFAFB; color:#0F1222; '
        'margin:0; padding:24px; line-height:1.55;">'
        f'<div style="{card_style}">'
        '<p style="font-size:12px; font-weight:600; color:#183F60; '
        'letter-spacing:0.04em; text-transform:uppercase; margin:0 0 8px;">GetSwydd</p>'
        f'<h1 style="font-size:18px; font-weight:600; margin:0 0 10px;">{escape(title)}</h1>'
        '<p style="font-size:14px; color:#5B6178; line-height:1.6; margin:0 0 16px;">'
        f"{escape(greeting)}, {escape(intro)}</p>"
        f"{body_html}"
        '<div style="margin:20px 0 18px;">'
        f'<a href="{escape(cta_url, quote=True)}" style="{btn_style}">'
        f"{escape(cta_label)}</a></div>"
        '<p style="font-size:12px; color:#5B6178; border-top:1px solid #E6E8EF; '
        'padding-top:14px; margin:0;">'
        f"{escape(copy['footer_prefix'])} "
        f'<a href="{escape(settings_url, quote=True)}" style="color:#183F60;">'
        f"{escape(copy['manage_settings'])}</a>{unsub_html}.</p>"
        "</div></body></html>"
    )


def render_notification_email(
    notification: Notification,
    user: User,
    *,
    settings: Settings,
    unsubscribe_url: str | None = None,
) -> tuple[str, str, str]:
    """Render (subject, text_body, html_body) in user.ui_language with escaped payloads."""
    lang = normalize_ui_lang(getattr(user, "ui_language", "en"))
    copy = NOTIFICATION_EMAIL_STRINGS[lang]
    base_url = settings.next_public_app_url.rstrip("/")
    settings_url = f"{base_url}/settings"
    payload = dict(notification.payload_json or {})
    first = _first_name(user.full_name)
    greeting = copy["greeting"].format(name=first)
    footer_unsub_txt = f"\n{copy['unsubscribe']}: {unsubscribe_url}" if unsubscribe_url else ""

    if notification.kind == "new_strong_match":
        title = str(payload.get("title") or "Role match")
        company = str(payload.get("company") or "Company")
        score = int(round(float(payload.get("final_score") or 0)))
        loc_text = format_location_i18n(
            lang, str(payload.get("location") or ""), bool(payload.get("is_remote"))
        )
        reasons = [str(r) for r in (payload.get("reasons") or [])[:2] if str(r).strip()]
        deadline = str(payload.get("deadline") or "").strip() or None
        detail_url = (
            f"{base_url}/jobs/{notification.job_id}"
            if notification.job_id
            else f"{base_url}/matches"
        )
        apply_url = sanitize_http_url(
            str(payload.get("apply_url")) if payload.get("apply_url") else None
        )

        subject = copy["strong_subject"].format(score=score, title=title, company=company)
        reason_lines_txt = "\n".join(f"- {r}" for r in reasons) or f"- {copy['default_reason']}"
        deadline_line_txt = (
            f"\n{copy['stated_deadline'].format(deadline=deadline)}" if deadline else ""
        )
        apply_line_txt = f"\n{copy['apply_directly']}: {apply_url}" if apply_url else ""
        text_body = (
            f"{greeting},\n\n"
            f"{copy['strong_intro']}\n"
            f"{title} — {company} ({loc_text})\n"
            f"{copy['strong_fit_label'].format(score=score)}{deadline_line_txt}\n\n"
            f"{copy['why_fits']}\n{reason_lines_txt}\n\n"
            f"{copy['view_details']}: {detail_url}{apply_line_txt}\n\n"
            f"{copy['manage_settings']}: {settings_url}{footer_unsub_txt}\n"
        )

        reason_items_html = "".join(
            f'<li style="margin:0 0 6px;">{escape(r)}</li>'
            for r in (reasons or [copy["default_reason"]])
        )
        deadline_html = (
            f'<p style="font-size:13px; color:#B45309; margin:8px 0 0;">'
            f"{escape(copy['stated_deadline'].format(deadline=deadline))}</p>"
            if deadline
            else ""
        )
        body_html = (
            '<div style="background:#F5F7FA; border-radius:8px; padding:14px 16px;">'
            f'<p style="font-size:15px; font-weight:600; margin:0 0 4px;" lang="en">'
            f"{escape(title)}</p>"
            '<p style="font-size:13px; color:#5B6178; margin:0;">'
            f'<span lang="en">{escape(company)}</span> · {escape(loc_text)} · '
            f"{escape(copy['strong_fit_label'].format(score=score))}</p>"
            f"{deadline_html}"
            '<ul style="font-size:13px; color:#0F1222; padding-left:18px; '
            'margin:12px 0 0;" lang="en">'
            f"{reason_items_html}</ul></div>"
        )
        html_body = _render_email_shell(
            lang=lang,
            title=subject,
            greeting=greeting,
            intro=copy["strong_intro"],
            body_html=body_html,
            cta_label=copy["strong_cta"],
            cta_url=detail_url,
            settings_url=settings_url,
            unsubscribe_url=unsubscribe_url,
        )
        return subject, text_body, html_body

    if notification.kind == "saved_search_match":
        title = str(payload.get("title") or "Role match")
        company = str(payload.get("company") or "Company")
        search_name = str(payload.get("search_name") or "Saved search")
        raw_score = payload.get("final_score")
        score_text = (
            copy["strong_fit_label"].format(score=int(round(float(raw_score))))
            if raw_score is not None
            else copy["new_match"]
        )
        loc_text = format_location_i18n(
            lang, str(payload.get("location") or ""), bool(payload.get("is_remote"))
        )
        reasons = [str(r) for r in (payload.get("reasons") or [])[:2] if str(r).strip()]
        detail_url = (
            f"{base_url}/jobs/{notification.job_id}"
            if notification.job_id
            else f"{base_url}/search"
        )
        apply_url = sanitize_http_url(
            str(payload.get("apply_url")) if payload.get("apply_url") else None
        )

        subject = copy["search_subject"].format(
            search_name=search_name, title=title, company=company
        )
        reason_lines_txt = "\n".join(f"- {r}" for r in reasons) or f"- {copy['saved_reason']}"
        apply_line_txt = f"\n{copy['apply_directly']}: {apply_url}" if apply_url else ""
        intro_text = copy["search_intro"].format(search_name=search_name)
        text_body = (
            f"{greeting},\n\n"
            f"{intro_text}\n"
            f"{title} — {company} ({loc_text}, {score_text})\n\n"
            f"{copy['why_fits']}\n{reason_lines_txt}\n\n"
            f"{copy['view_details']}: {detail_url}{apply_line_txt}\n\n"
            f"{copy['manage_settings']}: {settings_url}{footer_unsub_txt}\n"
        )
        reason_items_html = "".join(
            f'<li style="margin:0 0 6px;">{escape(r)}</li>'
            for r in (reasons or [copy["saved_reason"]])
        )
        body_html = (
            '<div style="background:#F5F7FA; border-radius:8px; padding:14px 16px;">'
            '<p style="font-size:12px; font-weight:600; color:#277ea3; margin:0 0 6px;">'
            f"{escape(copy['search_label'].format(search_name=search_name))}</p>"
            '<p style="font-size:15px; font-weight:600; margin:0 0 4px;" lang="en">'
            f"{escape(title)}</p>"
            '<p style="font-size:13px; color:#5B6178; margin:0;">'
            f'<span lang="en">{escape(company)}</span> · {escape(loc_text)} · '
            f"{escape(score_text)}</p>"
            '<ul style="font-size:13px; color:#0F1222; padding-left:18px; '
            'margin:12px 0 0;" lang="en">'
            f"{reason_items_html}</ul></div>"
        )
        html_body = _render_email_shell(
            lang=lang,
            title=subject,
            greeting=greeting,
            intro=intro_text,
            body_html=body_html,
            cta_label=copy["search_cta"],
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
        day_label = format_days_phrase(lang, days_left)
        loc_text = format_location_i18n(
            lang, str(payload.get("location") or ""), bool(payload.get("is_remote"))
        )
        detail_url = (
            f"{base_url}/jobs/{notification.job_id}" if notification.job_id else f"{base_url}/saved"
        )
        apply_url = sanitize_http_url(
            str(payload.get("apply_url")) if payload.get("apply_url") else None
        )

        subject = copy["deadline_subject"].format(day_label=day_label, title=title, company=company)
        apply_line_txt = f"\n{copy['apply_directly']}: {apply_url}" if apply_url else ""
        rem_text = copy["deadline_remaining"].format(deadline=deadline, day_label=day_label)
        text_body = (
            f"{greeting},\n\n"
            f"{copy['deadline_intro']}\n"
            f"{title} — {company} ({loc_text})\n"
            f"{rem_text}\n\n"
            f"{copy['view_details']}: {detail_url}{apply_line_txt}\n\n"
            f"{copy['manage_settings']}: {settings_url}{footer_unsub_txt}\n"
        )
        body_html = (
            '<div style="background:#FFFBEB; border:1px solid #FDE68A; '
            'border-radius:8px; padding:14px 16px;">'
            '<p style="font-size:15px; font-weight:600; margin:0 0 4px;" lang="en">'
            f"{escape(title)}</p>"
            '<p style="font-size:13px; color:#5B6178; margin:0 0 8px;">'
            f'<span lang="en">{escape(company)}</span> · {escape(loc_text)}</p>'
            f'<p style="font-size:13px; font-weight:600; color:#B45309; margin:0;">'
            f"{escape(rem_text)}</p></div>"
        )
        html_body = _render_email_shell(
            lang=lang,
            title=subject,
            greeting=greeting,
            intro=copy["deadline_intro"],
            body_html=body_html,
            cta_label=copy["deadline_cta"],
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
        loc_text = format_location_i18n(
            lang, str(payload.get("location") or ""), bool(payload.get("is_remote"))
        )

        subject = copy["followup_subject"].format(days=days_since, title=title, company=company)
        followup_body = copy["followup_body"].format(days=days_since)
        text_body = (
            f"{greeting},\n\n"
            f"{title} — {company} ({loc_text})\n"
            f"{followup_body}\n\n"
            f"{copy['followup_cta']}: {tracker_url}\n"
            f"{copy['view_details']}: {detail_url}\n\n"
            f"{copy['manage_settings']}: {settings_url}{footer_unsub_txt}\n"
        )
        body_html = (
            '<div style="background:#F5F7FA; border-radius:8px; padding:14px 16px;">'
            '<p style="font-size:15px; font-weight:600; margin:0 0 4px;" lang="en">'
            f"{escape(title)}</p>"
            '<p style="font-size:13px; color:#5B6178; margin:0 0 8px;">'
            f'<span lang="en">{escape(company)}</span> · {escape(loc_text)}</p>'
            f'<p style="font-size:13px; color:#0F1222; margin:0;">{escape(followup_body)}</p></div>'
        )
        html_body = _render_email_shell(
            lang=lang,
            title=subject,
            greeting=greeting,
            intro=copy["followup_intro"],
            body_html=body_html,
            cta_label=copy["followup_cta"],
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
    matches_url = f"{base_url}/matches"

    parts: list[str] = []
    if new_count:
        parts.append(
            f"{new_count}"
            if lang != "en"
            else (f"{new_count} match" + ("es" if new_count != 1 else ""))
        )
    if deadline_count:
        parts.append(
            format_days_phrase(lang, deadline_count)
            if lang != "en"
            else (f"{deadline_count} deadline" + ("s" if deadline_count != 1 else ""))
        )
    summary_phrase = ", ".join(parts) if parts else copy["digest_updates"]
    subject = copy["digest_subject"].format(summary=summary_phrase)

    txt_sections: list[str] = [f"{greeting},\n", f"{copy['digest_intro']}\n"]
    html_blocks: list[str] = []

    if new_matches:
        txt_sections.append(f"{copy['digest_top_matches']}:")
        items_html: list[str] = []
        for item in new_matches:
            j_title = str(item.get("title") or "Role")
            j_comp = str(item.get("company") or "Company")
            j_score = int(round(float(item.get("final_score") or 0)))
            j_id = item.get("job_id")
            j_url = f"{base_url}/jobs/{j_id}" if j_id else matches_url
            fit_label = copy["strong_fit_label"].format(score=j_score)
            txt_sections.append(f"- {j_title} ({j_comp}) [{fit_label}] -> {j_url}")
            items_html.append(
                '<li style="margin:0 0 8px;">'
                f'<a href="{escape(j_url, quote=True)}" style="color:#0F1222; '
                f'font-weight:600; text-decoration:none;" lang="en">{escape(j_title)}</a>'
                f' <span style="color:#5B6178;" lang="en">{escape(j_comp)}</span> '
                f'<span style="color:#5B6178;">({escape(fit_label)})</span></li>'
            )
        html_blocks.append(
            f'<p style="font-size:13px; font-weight:600; margin:0 0 8px;">'
            f"{escape(copy['digest_top_matches'])}</p>"
            f'<ul style="font-size:13px; padding-left:18px; margin:0 0 14px;">'
            f"{''.join(items_html)}</ul>"
        )

    if upcoming:
        txt_sections.append(f"\n{copy['digest_deadlines']}:")
        d_html: list[str] = []
        for item in upcoming:
            j_title = str(item.get("title") or "Role")
            j_comp = str(item.get("company") or "Company")
            j_dl = str(item.get("deadline") or "")
            j_days = int(item.get("days_left") or 0)
            j_id = item.get("job_id")
            j_url = f"{base_url}/jobs/{j_id}" if j_id else matches_url
            txt_sections.append(f"- {j_title} ({j_comp}) — {j_dl} ({j_days}d)")
            d_html.append(
                '<li style="margin:0 0 8px;">'
                f'<a href="{escape(j_url, quote=True)}" style="color:#0F1222; '
                f'font-weight:600; text-decoration:none;" lang="en">{escape(j_title)}</a>'
                f' <span style="color:#B45309;"><span lang="en">{escape(j_comp)}</span> · '
                f"{escape(j_dl)} ({escape(format_days_phrase(lang, j_days))})</span></li>"
            )
        html_blocks.append(
            f'<p style="font-size:13px; font-weight:600; margin:0 0 8px;">'
            f"{escape(copy['digest_deadlines'])}</p>"
            f'<ul style="font-size:13px; padding-left:18px; margin:0;">{"".join(d_html)}</ul>'
        )

    txt_sections.append(f"\n{copy['digest_cta']}: {matches_url}")
    txt_sections.append(f"{copy['manage_settings']}: {settings_url}{footer_unsub_txt}\n")
    text_body = "\n".join(txt_sections)

    body_html = (
        '<div style="background:#F5F7FA; border-radius:8px; padding:14px 16px;">'
        f"{''.join(html_blocks)}</div>"
    )
    html_body = _render_email_shell(
        lang=lang,
        title=subject,
        greeting=greeting,
        intro=copy["digest_intro"],
        body_html=body_html,
        cta_label=copy["digest_cta"],
        cta_url=matches_url,
        settings_url=settings_url,
        unsubscribe_url=unsubscribe_url,
    )
    return subject, text_body, html_body
