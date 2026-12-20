"""Localized transactional & notification email copy (en, te, hi)."""

from typing import Literal

UiLang = Literal["en", "te", "hi"]


def normalize_ui_lang(raw: str | None) -> UiLang:
    """Normalize arbitrary locale string into supported backend UI language."""
    val = (raw or "").strip().lower().split("-")[0]
    if val == "te":
        return "te"
    if val == "hi":
        return "hi"
    return "en"


def format_days_phrase(lang: UiLang, days: int) -> str:
    """Return human-readable day count using Latin digits in active language."""
    if lang == "te":
        return f"{days} రోజు" if days == 1 else f"{days} రోజులు"
    if lang == "hi":
        return f"{days} दिन"
    return f"{days} day" if days == 1 else f"{days} days"


def format_location_i18n(lang: UiLang, location: str, is_remote: bool) -> str:
    """Format job location string cleanly for en, te, or hi emails."""
    loc = location.strip()
    if lang == "te":
        if loc and is_remote:
            return f"{loc} (రిమోట్ అవకాశం)"
        if loc:
            return loc
        if is_remote:
            return "రిమోట్ (భారతదేశం)"
        return "భారతదేశం"
    if lang == "hi":
        if loc and is_remote:
            return f"{loc} (रिमोट विकल्प)"
        if loc:
            return loc
        if is_remote:
            return "रिमोट (भारत)"
        return "भारत"
    if loc and is_remote:
        return f"{loc} (Remote ok)"
    if loc:
        return loc
    if is_remote:
        return "Remote (India eligible)"
    return "India"


AUTH_EMAIL_STRINGS: dict[UiLang, dict[str, str]] = {
    "en": {
        "greeting": "Hi {name}",
        "verify_subject": "Verify your GetSwydd email",
        "verify_intro": (
            "confirm your email address to receive deadline reminders "
            "and daily opportunity digests."
        ),
        "verify_cta": "Verify email address",
        "verify_text_lead": (
            "Verify your email address to enable deadline reminders and daily digests:"
        ),
        "verify_footer": (
            "This link expires in {hours} hours. "
            "If you did not create a GetSwydd account, ignore this email."
        ),
        "reset_subject": "Reset your GetSwydd password",
        "reset_intro": "click below to choose a new password for your GetSwydd account.",
        "reset_cta": "Reset password",
        "reset_text_lead": "Use this one-time link to reset your GetSwydd password:",
        "reset_footer": "This link expires in {minutes} minutes.",
        "reset_text_ignore": (
            "If you didn't request a password reset, you can safely ignore this email."
        ),
    },
    "te": {
        "greeting": "నమస్కారం {name}",
        "verify_subject": "మీ GetSwydd ఇమెయిల్‌ను ధృవీకరించండి",
        "verify_intro": ("చివరి తేదీ రిమైండర్‌లు మరియు రోజువారీ అవకాశాల సారాంశాన్ని పొందడానికి మీ ఇమెయిల్ చిరునామాను నిర్ధారించండి."),
        "verify_cta": "ఇమెయిల్ ధృవీకరించండి",
        "verify_text_lead": ("చివరి తేదీ రిమైండర్‌లు మరియు రోజువారీ డైజెస్ట్ కోసం మీ ఇమెయిల్‌ను ధృవీకరించండి:"),
        "verify_footer": (
            "ఈ లింక్ {hours} గంటల్లో గడువు ముగుస్తుంది. మీరు GetSwydd ఖాతా సృష్టించకపోతే ఈ ఇమెయిల్‌ను విస్మరించండి."
        ),
        "reset_subject": "మీ GetSwydd పాస్‌వర్డ్‌ను రీసెట్ చేయండి",
        "reset_intro": "మీ GetSwydd ఖాతాకు కొత్త పాస్‌వర్డ్‌ను ఎంచుకోవడానికి క్రింద క్లిక్ చేయండి.",
        "reset_cta": "పాస్‌వర్డ్ రీసెట్ చేయండి",
        "reset_text_lead": "మీ GetSwydd పాస్‌వర్డ్‌ను రీసెట్ చేయడానికి ఈ వన్-టైమ్ లింక్‌ను ఉపయోగించండి:",
        "reset_footer": "ఈ లింక్ {minutes} నిమిషాల్లో గడువు ముగుస్తుంది.",
        "reset_text_ignore": "మీరు పాస్‌వర్డ్ రీసెట్ అభ్యర్థించకపోతే ఈ ఇమెయిల్‌ను విస్మరించండి.",
    },
    "hi": {
        "greeting": "नमस्ते {name}",
        "verify_subject": "अपना GetSwydd ईमेल सत्यापित करें",
        "verify_intro": (
            "अंतिम तिथि अनुस्मारक और दैनिक अवसर सारांश प्राप्त करने के लिए अपने ईमेल पते की पुष्टि करें।"
        ),
        "verify_cta": "ईमेल सत्यापित करें",
        "verify_text_lead": (
            "अंतिम तिथि अनुस्मारक और दैनिक डाइजेस्ट सक्षम करने के लिए अपना ईमेल सत्यापित करें:"
        ),
        "verify_footer": (
            "यह लिंक {hours} घंटों में समाप्त हो जाएगा। "
            "यदि आपने GetSwydd खाता नहीं बनाया है, तो इस ईमेल को अनदेखा करें।"
        ),
        "reset_subject": "अपना GetSwydd पासवर्ड रीसेट करें",
        "reset_intro": "अपने GetSwydd खाते के लिए नया पासवर्ड चुनने के लिए नीचे क्लिक करें।",
        "reset_cta": "पासवर्ड रीसेट करें",
        "reset_text_lead": "अपना GetSwydd पासवर्ड रीसेट करने के लिए इस एक-बार उपयोग लिंक का उपयोग करें:",
        "reset_footer": "यह लिंक {minutes} मिनट में समाप्त हो जाएगा।",
        "reset_text_ignore": "यदि आपने पासवर्ड रीसेट का अनुरोध नहीं किया है, तो इस ईमेल को अनदेखा करें।",
    },
}


NOTIFICATION_EMAIL_STRINGS: dict[UiLang, dict[str, str]] = {
    "en": {
        "greeting": "Hi {name}",
        "footer_prefix": "You are receiving this alert based on your GetSwydd preferences.",
        "manage_settings": "Manage notification settings",
        "unsubscribe": "Unsubscribe",
        "why_fits": "Why it fits:",
        "default_reason": "Matches your confirmed skills.",
        "saved_reason": "Matches your saved search criteria.",
        "view_details": "View details",
        "apply_directly": "Apply directly",
        "strong_subject": "Strong match ({score}%): {title} at {company}",
        "strong_intro": "here is a new strong opportunity matching your confirmed profile:",
        "strong_cta": "View match details",
        "strong_fit_label": "{score}% fit",
        "stated_deadline": "Stated deadline: {deadline}",
        "search_subject": "Saved search alert ({search_name}): {title} at {company}",
        "search_intro": 'a new opening matched your saved search "{search_name}":',
        "search_label": "Saved search: {search_name}",
        "search_cta": "View opportunity",
        "new_match": "New match",
        "deadline_subject": "Deadline in {day_label}: {title} at {company}",
        "deadline_intro": "an upcoming application deadline needs your attention:",
        "deadline_cta": "Review & apply",
        "deadline_remaining": "Deadline: {deadline} ({day_label} remaining)",
        "followup_subject": "Follow-up reminder ({days}d): {title} at {company}",
        "followup_intro": "time for an application follow-up check-in:",
        "followup_cta": "Open Application Tracker",
        "followup_body": "Moved to Applied {days} days ago with no stage update yet.",
        "digest_subject": "Your GetSwydd daily digest: {summary}",
        "digest_intro": "here are today's un-notified matches and upcoming deadlines:",
        "digest_cta": "Browse pool listings",
        "digest_top_matches": "New strong matches",
        "digest_deadlines": "Upcoming deadlines",
        "digest_updates": "updates",
        "unsub_invalid_title": "Invalid unsubscribe link",
        "unsub_missing_token": "Missing unsubscribe token.",
        "unsub_expired_title": "Link expired or invalid",
        "unsub_expired_body": (
            "This unsubscribe link is invalid or has expired. "
            "You can turn off email alerts anytime from Settings."
        ),
        "unsub_confirm_title": "Turn off email alerts?",
        "unsub_confirm_body": (
            "Click below to turn off GetSwydd notification emails. "
            "Your in-app inbox alerts will remain enabled."
        ),
        "unsub_btn": "Unsubscribe from emails",
        "unsub_done_title": "Unsubscribed",
        "unsub_done_body": (
            "Email notifications have been turned off. "
            "You can re-enable them anytime from Settings."
        ),
    },
    "te": {
        "greeting": "నమస్కారం {name}",
        "footer_prefix": "మీ GetSwydd ప్రాధాన్యతల ఆధారంగా ఈ అలర్ట్ పంపబడింది.",
        "manage_settings": "నోటిఫికేషన్ సెట్టింగ్‌లను నిర్వహించండి",
        "unsubscribe": "అన్‌సబ్‌స్క్రైబ్ చేయండి",
        "why_fits": "సరిపోలే కారణాలు:",
        "default_reason": "మీ నిర్ధారించిన నైపుణ్యాలకు సరిపోతుంది.",
        "saved_reason": "మీ సేవ్ చేసిన శోధనకు సరిపోతుంది.",
        "view_details": "వివరాలు చూడండి",
        "apply_directly": "నేరుగా దరఖాస్తు చేయండి",
        "strong_subject": "బలమైన మ్యాచ్ ({score}%): {title} — {company}",
        "strong_intro": "మీ నిర్ధారించిన ప్రొఫైల్‌కు సరిపోయే కొత్త అవకాశం ఇక్కడ ఉంది:",
        "strong_cta": "మ్యాచ్ వివరాలు చూడండి",
        "strong_fit_label": "{score}% ఫిట్",
        "stated_deadline": "చివరి తేదీ: {deadline}",
        "search_subject": "సేవ్ చేసిన శోధన అలర్ట్ ({search_name}): {title} — {company}",
        "search_intro": 'మీ సేవ్ చేసిన శోధన "{search_name}" కు కొత్త ఉద్యోగం సరిపోయింది:',
        "search_label": "సేవ్ చేసిన శోధన: {search_name}",
        "search_cta": "అవకాశం చూడండి",
        "new_match": "కొత్త మ్యాచ్",
        "deadline_subject": "{day_label} లో చివరి తేదీ: {title} — {company}",
        "deadline_intro": "త్వరలో ముగియనున్న దరఖాస్తు చివరి తేదీపై దృష్టి పెట్టండి:",
        "deadline_cta": "సమీక్షించి దరఖాస్తు చేయండి",
        "deadline_remaining": "చివరి తేదీ: {deadline} ({day_label} మిగిలి ఉన్నాయి)",
        "followup_subject": "ఫాలో-అప్ రిమైండర్ ({days} రోజులు): {title} — {company}",
        "followup_intro": "దరఖాస్తు ఫాలో-అప్ సమయం:",
        "followup_cta": "అప్లికేషన్ ట్రాకర్ తెరవండి",
        "followup_body": "{days} రోజుల క్రితం Applied స్థితికి మార్చారు; ఇంకా అప్‌డేట్ లేదు.",
        "digest_subject": "మీ GetSwydd రోజువారీ సారాంశం: {summary}",
        "digest_intro": "ఈరోజు కొత్త మ్యాచ్‌లు మరియు రాబోయే చివరి తేదీలు ఇక్కడ ఉన్నాయి:",
        "digest_cta": "పూల్ జాబితాలను చూడండి",
        "digest_top_matches": "కొత్త బలమైన మ్యాచ్‌లు",
        "digest_deadlines": "రాబోయే చివరి తేదీలు",
        "digest_updates": "అప్‌డేట్‌లు",
        "unsub_invalid_title": "చెల్లని అన్‌సబ్‌స్క్రైబ్ లింక్",
        "unsub_missing_token": "అన్‌సబ్‌స్క్రైబ్ టోకెన్ లేదు.",
        "unsub_expired_title": "లింక్ గడువు ముగిసింది లేదా చెల్లదు",
        "unsub_expired_body": (
            "ఈ అన్‌సబ్‌స్క్రైబ్ లింక్ చెల్లదు లేదా గడువు ముగిసింది. మీరు ఎప్పుడైనా Settings నుండి ఇమెయిల్ అలర్ట్‌లను ఆపవచ్చు."
        ),
        "unsub_confirm_title": "ఇమెయిల్ అలర్ట్‌లను ఆపాలా?",
        "unsub_confirm_body": ("GetSwydd నోటిఫికేషన్ ఇమెయిల్‌లను ఆపడానికి క్రింద క్లిక్ చేయండి. యాప్‌లోని అలర్ట్‌లు కొనసాగుతాయి."),
        "unsub_btn": "ఇమెయిల్‌ల నుండి అన్‌సబ్‌స్క్రైబ్ చేయండి",
        "unsub_done_title": "అన్‌సబ్‌స్క్రైబ్ పూర్తయింది",
        "unsub_done_body": ("ఇమెయిల్ నోటిఫికేషన్‌లు ఆపివేయబడ్డాయి. మీరు ఎప్పుడైనా Settings లో తిరిగి ఆన్ చేయవచ్చు."),
    },
    "hi": {
        "greeting": "नमस्ते {name}",
        "footer_prefix": "यह अलर्ट आपकी GetSwydd प्राथमिकताओं के आधार पर भेजा गया है।",
        "manage_settings": "सूचना सेटिंग्स प्रबंधित करें",
        "unsubscribe": "सदस्यता समाप्त करें",
        "why_fits": "यह क्यों उपयुक्त है:",
        "default_reason": "आपकी पुष्टि की गई स्किल्स से मेल खाता है।",
        "saved_reason": "आपकी सहेजी गई खोज से मेल खाता है।",
        "view_details": "विवरण देखें",
        "apply_directly": "सीधे आवेदन करें",
        "strong_subject": "मजबूत मैच ({score}%): {title} — {company}",
        "strong_intro": "आपकी पुष्टि की गई प्रोफ़ाइल के अनुरूप एक नया मजबूत अवसर यहाँ है:",
        "strong_cta": "मैच विवरण देखें",
        "strong_fit_label": "{score}% फिट",
        "stated_deadline": "अंतिम तिथि: {deadline}",
        "search_subject": "सहेजी गई खोज अलर्ट ({search_name}): {title} — {company}",
        "search_intro": 'आपकी सहेजी गई खोज "{search_name}" से एक नया अवसर मिला है:',
        "search_label": "सहेजी गई खोज: {search_name}",
        "search_cta": "अवसर देखें",
        "new_match": "नया मैच",
        "deadline_subject": "{day_label} में अंतिम तिथि: {title} — {company}",
        "deadline_intro": "आगामी आवेदन अंतिम तिथि पर ध्यान दें:",
        "deadline_cta": "समीक्षा करें और आवेदन करें",
        "deadline_remaining": "अंतिम तिथि: {deadline} ({day_label} शेष)",
        "followup_subject": "फ़ॉलो-अप अनुस्मारक ({days} दिन): {title} — {company}",
        "followup_intro": "आवेदन फ़ॉलो-अप जाँच का समय:",
        "followup_cta": "एप्लिकेशन ट्रैकर खोलें",
        "followup_body": "{days} दिन पहले Applied में ले जाया गया था; अभी कोई नया चरण नहीं है।",
        "digest_subject": "आपका GetSwydd दैनिक सारांश: {summary}",
        "digest_intro": "यहाँ आज के नए मैच और आगामी अंतिम तिथियाँ हैं:",
        "digest_cta": "पूल लिस्टिंग देखें",
        "digest_top_matches": "नए मजबूत मैच",
        "digest_deadlines": "आगामी अंतिम तिथियाँ",
        "digest_updates": "अपडेट",
        "unsub_invalid_title": "अमान्य सदस्यता समाप्त लिंक",
        "unsub_missing_token": "अनसब्सक्राइब टोकन अनुपस्थित है।",
        "unsub_expired_title": "लिंक समाप्त या अमान्य है",
        "unsub_expired_body": (
            "यह लिंक अमान्य है या समाप्त हो चुका है। आप Settings से कभी भी ईमेल अलर्ट बंद कर सकते हैं।"
        ),
        "unsub_confirm_title": "ईमेल अलर्ट बंद करें?",
        "unsub_confirm_body": (
            "GetSwydd ईमेल सूचनाएँ बंद करने के लिए नीचे क्लिक करें। ऐप के अंदर अलर्ट चालू रहेंगे।"
        ),
        "unsub_btn": "ईमेल से अनसब्सक्राइब करें",
        "unsub_done_title": "सदस्यता समाप्त",
        "unsub_done_body": (
            "ईमेल सूचनाएँ बंद कर दी गई हैं। आप Settings से उन्हें कभी भी फिर से चालू कर सकते हैं।"
        ),
    },
}
