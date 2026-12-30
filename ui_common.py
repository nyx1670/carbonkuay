"""
Shared UI building blocks used by every page: global styling, the top
navigation bar, and the homepage hero banner. Centralizing these here means
each page file only needs a couple of lines to get a consistent look
instead of copy-pasting CSS/markup everywhere.
"""

import base64
import re
import uuid
from pathlib import Path
import os
import streamlit as st
import streamlit.components.v1 as components
from ui_auth import LOGIN_DISABLED
import time

ASSETS_DIR = Path(__file__).parent / "assets"
LOGO_PATH = ASSETS_DIR / "logo_small.png"
HERO_BG_PATH = ASSETS_DIR / "hero_banner.jpg"

# Height reserved for the navbar; also used to push page content down
# so it isn't hidden underneath it. Keep these in sync.
HEADER_HEIGHT_PX = 0  # Streamlit's own toolbar (Deploy button, menu), pinned to its native size below
NAVBAR_HEIGHT_PX = 110
NAVBAR_TOP_PX = 0
NAVBAR_GAP_PX = 24
CONTENT_TOP_OFFSET_PX = NAVBAR_TOP_PX + NAVBAR_HEIGHT_PX + NAVBAR_GAP_PX

# (label shown in navbar, path to the page file relative to app.py)
# NOTE: "Contact" and "About Us" are rendered via raw HTML to allow CSS
# drop-down targeting without Streamlit container interference.
# Page FILE paths, not URLs. st.page_link needs the file so it can navigate
# inside the running session; a URL would reload the document and start a
# new session, which logs the user out.
ABOUT_US_PAGE = "pages/4_About_Us.py"
CONTACT_PAGE = "pages/3_Contact.py"
CONSULTANT_PAGE = "pages/2_Professional_Consultant.py"
ACCOUNT_PAGE = "pages/8_Account.py"
AWARDS_PAGE = "pages/9_Awards.py"
WORKS_PAGE = "pages/10_Our_Works.py"

# Shown under "About Us" in the navbar and on the About Us page.
ABOUT_LINKS = [
    ("Contact Us", CONTACT_PAGE),
    ("Awards", AWARDS_PAGE),
    ("Our Works", WORKS_PAGE),
]

# The lower row of the header: (label, page it opens, submenu). A group opens
# its first page, so it still works where there is no hover.
NAV_MENU = [
    ("Carbon Footprint Management", "pages/1_Emission_Calculation.py", [
        ("Data Entry", "pages/1_Emission_Calculation.py"),
        ("Emission Factors", "pages/13_Emission_Factors.py"),
    ]),
    ("Analytics", "pages/6_Monthly_Report.py", [
        ("Monthly Report", "pages/6_Monthly_Report.py"),
        ("Charts and Comparison", "pages/12_Charts.py"),
        ("Professional Consultant", CONSULTANT_PAGE),
    ]),
    ("Carbon Transaction", "pages/7_Carbon_Link.py", [
        ("Carbon Link", "pages/7_Carbon_Link.py"),
        ("Sell Carbon Credit", "pages/5_Sell_Carbon_Credit.py"),
    ]),
    ("About Us", ABOUT_US_PAGE, ABOUT_LINKS),
]

# Kept for anything still linking by URL.
ABOUT_US_TARGET = "/About_Us"
CONTACT_TARGET = "/Contact"
CONSULTANT_TARGET = "/Professional_Consultant"
ACCOUNT_TARGET = "/Account"

# Read straight from session state rather than importing ui_auth, so the
# navbar still renders on any page that has not wired up authentication.
_SESSION_USER_KEY = "auth_user"
_SESSION_NAME_KEY = "auth_display_name"

_NAVBAR_FIX_SCRIPT = """
<script>
(function() {
    function fixNavbar() {
        try {
            var doc = window.parent.document;
            if (!doc.getElementById('old-fix')) {
                var style = doc.createElement('style');
                style.id = 'old-fix';
                style.textContent = [
                    'header[data-testid="stHeader"] { display: none !important; visibility: hidden !important; height: 0 !important; overflow: hidden !important; }',
                    '[data-testid="stToolbar"], [data-testid="stDecoration"], [data-testid="stStatusWidget"] { display: none !important; visibility: hidden !important; height: 0 !important; overflow: hidden !important; }',
                    '[data-testid="stExpandSidebarButton"], [data-testid="stSidebarCollapseButton"], [data-testid="stSidebarCollapsedControl"] { display: none !important; visibility: hidden !important; height: 0 !important; width: 0 !important; overflow: hidden !important; }',
                    'span[data-testid="stIconMaterial"] { font-size: 0 !important; line-height: 0 !important; width: 0 !important; overflow: hidden !important; }'
                ].join('\\n');
                doc.head.appendChild(style);
            }
            var marker = doc.getElementById('carbonlens-navbar-marker');
            if (!marker) { return; }
            var blocks = doc.querySelectorAll('[data-testid="stHorizontalBlock"]');
            var target = null;
            for (var i = 0; i < blocks.length; i++) {
                var block = blocks[i];
                var relation = marker.compareDocumentPosition(block);
                if (relation & Node.DOCUMENT_POSITION_FOLLOWING) {
                    target = block;
                    break;
                }
            }
            var tagged = doc.querySelectorAll('.carbonlens-fixed-navbar');
            for (var j = 0; j < tagged.length; j++) {
                if (tagged[j] !== target) {
                    tagged[j].classList.remove('carbonlens-fixed-navbar');
                    tagged[j].__carbonlensHeightObserved = false;
                }
            }
            if (target) {
                target.classList.add('carbonlens-fixed-navbar');
            }
        } catch (e) {
            /* ignore */
        }
    }

    function killTopGap() {
        try {
            var doc = window.parent.document;
            var marker = doc.getElementById('carbonlens-navbar-marker');
            if (!marker) { return; }
            var el = marker;
            var hops = 0;
            while (el && el.tagName !== 'BODY' && hops < 12) {
                var cs = window.parent.getComputedStyle(el);
                var pt = parseFloat(cs.paddingTop) || 0;
                var mt = parseFloat(cs.marginTop) || 0;
                var isPageBox = el.getAttribute('data-testid') === 'stMainBlockContainer';
                if (pt > 4 && !isPageBox) { el.style.setProperty('padding-top', '0px', 'important'); }
                if (mt > 4) { el.style.setProperty('margin-top', '0px', 'important'); }
                el = el.parentElement;
                hops++;
            }
        } catch (e) {
            /* ignore */
        }
    }

    function killIframeGaps() {
        try {
            var doc = window.parent.document;
            var iframes = doc.querySelectorAll('iframe');
            for (var i = 0; i < iframes.length; i++) {
                var el = iframes[i].closest('[data-testid="element-container"]');
                if (el) {
                    el.style.setProperty('margin', '0px', 'important');
                    el.style.setProperty('padding', '0px', 'important');
                    el.style.setProperty('line-height', '0', 'important');
                }
            }
        } catch (e) {
            /* ignore */
        }
    }

    function observeNavbarHeight() {
        try {
            var doc = window.parent.document;
            var navbar = doc.querySelector('.carbonlens-fixed-navbar');
            if (!navbar || navbar.__carbonlensHeightObserved) { return; }
            navbar.__carbonlensHeightObserved = true;

            function applyHeight() {
                var rect = navbar.getBoundingClientRect();
                var total = rect.height + 24;
                doc.documentElement.style.setProperty('--carbonlens-navbar-height', total + 'px');
            }

            var ticking = false;
            function scheduleApplyHeight() {
                if (ticking) { return; }
                ticking = true;
                window.parent.requestAnimationFrame(function() {
                    applyHeight();
                    ticking = false;
                });
            }

            applyHeight();
            if (window.parent.ResizeObserver) {
                var ro = new window.parent.ResizeObserver(function() { scheduleApplyHeight(); });
                ro.observe(navbar);
            }
            window.parent.addEventListener('resize', scheduleApplyHeight);
        } catch (e) {
            /* ignore */
        }
    }

    function runFixes() {
        fixNavbar();
        killTopGap();
        killIframeGaps();
        observeNavbarHeight();
    }

    runFixes();
    setTimeout(runFixes, 50);
    setTimeout(runFixes, 300);
    setTimeout(runFixes, 1000);
    setTimeout(runFixes, 2000);
    try {
        var doc = window.parent.document;
        if (!doc.__carbonlensNavbarObserver) {
            var observer = new MutationObserver(function() { runFixes(); });
            observer.observe(doc.body, { childList: true, subtree: true });
            doc.__carbonlensNavbarObserver = observer;
        }
    } catch (e) {
        /* ignore */
    }
})();
</script>
"""

_GTRANSLATE_SCRIPT = """
<script>
(function() {
    var doc = window.parent.document;
    
    if (!doc.getElementById('gtranslate-init')) {
        var initScript = doc.createElement('script');
        initScript.id = 'gtranslate-init';
        initScript.textContent = "function googleTranslateElementInit() { new google.translate.TranslateElement({pageLanguage: 'en', includedLanguages: 'en,ja,th', layout: google.translate.TranslateElement.InlineLayout.SIMPLE}, 'google_translate_element'); }";
        doc.head.appendChild(initScript);

        var script = doc.createElement('script');
        script.src = 'https://translate.google.com/translate_a/element.js?cb=googleTranslateElementInit';
        doc.head.appendChild(script);
    }

    if (!doc.getElementById('gtranslate-css')) {
        var style = doc.createElement('style');
        style.id = 'gtranslate-css';
        style.textContent = `
            .goog-te-banner-frame.skiptranslate, 
            iframe.goog-te-banner-frame,
            .VIpgJd-ZVi9od-ORHb-OEVmcd { 
                display: none !important; 
                visibility: hidden !important;
            }
            
            body { 
                top: 0px !important; 
                position: static !important; 
            }
            
            .goog-te-gadget-simple {
                background-color: transparent !important;
                border: none !important;
                padding: 0.45rem 0.8rem !important;
                border-radius: 0 !important;
                display: inline-flex !important;
                align-items: center !important;
                justify-content: center !important;
                cursor: pointer !important;
                transition: all 0.2s ease !important;
                box-sizing: border-box !important;
            }
            
            .goog-te-gadget-simple:hover {
                background-color: rgba(15, 23, 42, 0.75) !important;
            }
            
            .goog-te-gadget-simple span {
                display: none !important;
            }
            
            .goog-te-gadget-simple img {
                display: none !important;
            }
            
            .goog-te-gadget-simple:before {
                content: '' !important;
                width: 26px !important;
                height: 26px !important;
                display: block !important;
                background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23FFFFFF' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Ccircle cx='12' cy='12' r='10'%3E%3C/circle%3E%3Cline x1='2' y1='12' x2='22' y2='12'%3E%3C/line%3E%3Cpath d='M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10z'%3E%3C/path%3E%3C/svg%3E") !important;
                background-size: contain !important;
                background-repeat: no-repeat !important;
                background-position: center !important;
                transition: transform 0.2s ease, opacity 0.2s ease !important;
            }

            .goog-te-gadget-simple:hover:before {
                transform: scale(1.12) !important;
            }
        `;
        doc.head.appendChild(style);
    }
})();
</script>
"""

def _b64(path: Path):
    if not path.exists():
        return None
    with open(path, "rb") as f:
        return base64.b64encode(f.read()).decode()

# ---------------------------------------------------------------------------
# Global styling
# ---------------------------------------------------------------------------

def inject_global_styles(hide_sidebar: bool = False) -> None:
    sidebar_css = (
        '[data-testid="stSidebar"] { display: none !important; }'
        if hide_sidebar
        else ""
    )
    st.markdown(
        f"""
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Noto+Sans:wght@400;500;600;700;800&family=Noto+Sans+Thai:wght@400;500;600;700;800&family=Noto+Sans+JP:wght@400;500;600;700;800&display=swap');
        
        html, body, [class*="css"] * {{ 
            font-size: 25px; 
            font-family: 'Noto Sans', 'Noto Sans Thai', 'Noto Sans JP', sans-serif !important;
            color: #FFFFFF;
        }}

        /* Streamlit's own classes are st-emotion-cache-*, which the rule above
           never matches, so the font has to be named on real containers. */
        .stApp, .stApp label, .stApp input, .stApp textarea, .stApp button,
        .stApp [data-testid="stMarkdownContainer"],
        .stApp [data-testid="stCaptionContainer"],
        .stApp [data-testid="stCaptionContainer"] *:not([data-testid="stIconMaterial"]):not(code):not(pre),
        .stApp [data-testid="stMultiSelect"] div:not([data-testid="stIconMaterial"]),
        .stApp [data-testid="stMultiSelect"] span:not([data-testid="stIconMaterial"]),
        .stApp [data-testid="stMarkdownContainer"] *:not([data-testid="stIconMaterial"]):not(code):not(pre) {{
            font-family: 'Noto Sans', 'Noto Sans Thai', 'Noto Sans JP', sans-serif !important;
        }}

        /* Explicit dark background — reinforces the .streamlit/config.toml
           theme for the containers Streamlit itself paints directly. */
        html, body, .stApp,
        [data-testid="stAppViewContainer"],
        [data-testid="stMain"],
        section.main {{
            background-color: #0E1117 !important;
        }}

        /* Native Streamlit headings (st.title/header/subheader) otherwise
           inherit the body serif font above -- give them the same display
           font the homepage hero/carousel titles use, so heading style is
           consistent across the whole app, not just the homepage. */
        h1, h2, h3 {{
            font-family: 'Noto Sans', 'Noto Sans Thai', 'Noto Sans JP', sans-serif !important;
        }}
        h2 {{ font-size: 2.0rem !important; }}
        h3 {{ font-size: 1.5rem !important; }}
        p, li, label, span {{ font-size: 1.05rem; }}
        
        /* Force Streamlit input labels to change size and font cleanly */
        div[data-testid="stWidgetLabel"] p,
        label[data-baseweb="checkbox"] div,
        label[data-baseweb="radio"] div {{
            font-size: 24px !important;
            font-family: 'Noto Sans', 'Noto Sans Thai', 'Noto Sans JP', sans-serif !important;
            /* Light teal from the logo: readable on #0E1117. */
            color: #6EDCA8 !important;
            font-weight: 600 !important;
        }}

        /* ------------------------------------------------------------------
           DROPDOWNS AND POPOVERS

           The global `color: #FFFFFF` above applies to menus too, but
           BaseWeb paints its popover surfaces light -- which produced white
           text on a white background in every selectbox and in the data
           editor's cell dropdowns. Painting the surfaces dark fixes the
           pairing rather than fighting it rule by rule.
           ------------------------------------------------------------------ */
        div[data-baseweb="popover"],
        div[data-baseweb="menu"],
        div[data-baseweb="select"] ul,
        ul[role="listbox"] {{
            background-color: #1A1F2B !important;
            border: 1px solid #39465E !important;
        }}
        div[data-baseweb="popover"] *,
        div[data-baseweb="menu"] *,
        ul[role="listbox"] li,
        ul[role="listbox"] li * {{
            color: #F3F4F6 !important;
        }}
        ul[role="listbox"] li:hover,
        li[role="option"]:hover {{
            background-color: #2C3444 !important;
        }}
        li[role="option"][aria-selected="true"] {{
            background-color: #3F6B2E !important;
        }}

        /* The closed selectbox / multiselect control itself */
        div[data-baseweb="select"] > div {{
            background-color: #1A1F2B !important;
            border-color: #39465E !important;
        }}
        div[data-baseweb="select"] div,
        div[data-baseweb="select"] span,
        div[data-baseweb="select"] input {{
            color: #F3F4F6 !important;
        }}
        span[data-baseweb="tag"] {{
            background-color: #3F6B2E !important;
            color: #FFFFFF !important;
        }}

        /* Text inputs, number inputs and text areas */
        .stTextInput input, .stNumberInput input, .stTextArea textarea {{
            background-color: #1A1F2B !important;
            color: #F3F4F6 !important;
            border-color: #39465E !important;
        }}

        /* Captions and help text: #9CA3AF is too dim on black for the
           hints that explain what a field means. */
        [data-testid="stCaptionContainer"],
        [data-testid="stCaptionContainer"] * {{
            color: #C7CDD6 !important;
        }}

        /* Headings: Streamlit's newer DOM does not always match the
           [class*="css"] selector above, which left h4/h5/h6 rendering in
           their default near-black on the dark page. */
        h1, h2, h3, h4, h5, h6,
        .stMarkdown h1, .stMarkdown h2, .stMarkdown h3,
        .stMarkdown h4, .stMarkdown h5, .stMarkdown h6 {{
            color: #FFFFFF !important;
        }}
        .stMarkdown p, .stMarkdown li, .stMarkdown strong {{
            color: #E8EAED !important;
        }}

        /* The sidebar painted white behind the dark page, showing as a
           bright strip down the left edge. */
        [data-testid="stSidebar"],
        [data-testid="stSidebarContent"],
        section[data-testid="stSidebar"] > div {{
            background-color: #141925 !important;
        }}

        /* Tab labels */
        button[data-baseweb="tab"] {{ color: #C7CDD6 !important; }}
        button[data-baseweb="tab"][aria-selected="true"] {{
            color: #FFFFFF !important;
        }}

        /* Dataframe and data editor body text */
        [data-testid="stDataFrame"] *, [data-testid="stDataEditor"] *,
        .glideDataEditor {{
            color: #F3F4F6;
        }}

        /* 2.1rem truncated six-figure values to "447.6 tC…" in a four-column
           metric row. */
        [data-testid="stMetricValue"] {{
            font-size: 1.55rem !important;
            white-space: nowrap;
        }}
        [data-testid="stMetricLabel"] {{ font-size: 1.05rem !important; }}
        div[data-testid="stSidebar"] * {{ font-size: 1.05rem; }}

        /* Bound the sidebar's stacking context so it can never render above
           the fixed navbar (z-index: 99999), regardless of Streamlit's own
           default stacking order for the sidebar element. */
        [data-testid="stSidebar"] {{
            z-index: 100 !important;
        }}
        .stButton > button {{ font-size: 1.05rem; padding: 0.6rem 1.2rem; }}

        [data-testid="stSidebarContent"] {{
            padding-top: calc(var(--carbonlens-navbar-height, {CONTENT_TOP_OFFSET_PX}px) / 2) !important;
        }}

        .block-container,
        [data-testid="stMainBlockContainer"],
        [data-testid="stAppViewBlockContainer"],
        [data-testid="stMain"] > div,
        section.main > div {{
            max-width: 100% !important;
            padding-left: 3rem !important;
            padding-right: 3rem !important;
            padding-top: var(--carbonlens-navbar-height, {CONTENT_TOP_OFFSET_PX}px) !important;
            margin-top: 0 !important;
        }}

        [data-testid="stAppViewContainer"] .element-container:first-of-type {{
            margin-top: 0 !important;
        }}

        [data-testid="stSidebarNav"] {{ display: none; }}

        {sidebar_css}

        header[data-testid="stHeader"] {{
            font-size: 16px !important;
            height: {HEADER_HEIGHT_PX}px !important;
        }}

        [data-testid="stVerticalBlock"] {{
            gap: 0rem !important;
        }}

        [data-testid="element-container"]:has(iframe) {{
            margin: 0 !important;
            padding: 0 !important;
        }}

        .carbonlens-fixed-navbar {{
            position: fixed !important;
            top: 0 !important;
            left: 0 !important;
            right: 0 !important;
            width: auto !important;
            z-index: 99999 !important;
            background-color: rgba(6, 14, 24, 0.96) !important;
            backdrop-filter: blur(12px) !important;
            -webkit-backdrop-filter: blur(12px) !important;
            transition: background-color 0.3s ease, box-shadow 0.3s ease !important;
            border-radius: 0 !important;
            box-shadow: 0 4px 16px rgba(0, 0, 0, 0.15) !important;
            margin: 0 !important;
            padding: 0.7rem 2rem !important;
            min-height: {NAVBAR_HEIGHT_PX}px !important;
            box-sizing: border-box !important;
            overflow: visible !important;
            
            display: flex !important;
            flex-wrap: nowrap !important;
            align-items: center !important;
            justify-content: space-between !important;
            gap: 16px 12px !important;
        }}

        .carbonlens-fixed-navbar:hover {{
            background-color: rgba(6, 14, 24, 0.98) !important;
            box-shadow: 0 4px 16px rgba(0, 0, 0, 0.4) !important;
        }}

        .carbonlens-fixed-navbar [data-testid="column"] {{
            display: flex !important;
            flex: 0 0 auto !important;
            width: auto !important;
            align-items: center !important;
            justify-content: center !important;
            height: auto !important;
            padding: 0 4px !important;
            margin: 0 !important;
        }}

        .carbonlens-fixed-navbar [data-testid="element-container"],
        .carbonlens-fixed-navbar .stMarkdown,
        .carbonlens-fixed-navbar [data-testid="stMarkdownContainer"],
        .carbonlens-fixed-navbar [data-testid="stMarkdownContainer"] p {{
            margin: 0 !important;
            padding: 0 !important;
            display: flex !important;
            align-items: center !important;
            justify-content: center !important;
            height: 100% !important;
            line-height: 1 !important;
        }}
        
        /* ------------------------------------------------------------- */
        /* Standard Navigation Links                                     */
        /* ------------------------------------------------------------- */
        .carbonlens-fixed-navbar [data-testid="stPageLink"] {{
            width: auto !important;
            background-color: transparent !important; 
            padding: 0.45rem 0.5rem !important; 
            border-radius: 0 !important;
            border: none !important; 
            display: inline-flex !important;
            align-items: center !important;
            justify-content: center !important;
            transition: all 0.2s ease !important;
            box-shadow: none !important;
            margin: 0 !important;
        }}

        .carbonlens-fixed-navbar [data-testid="stPageLink"] a,
        .carbonlens-fixed-navbar [data-testid="stPageLink"] button {{
            background: transparent !important;
            border: none !important;
            padding: 0 !important;
            margin: 0 !important;
        }}

        .carbonlens-fixed-navbar [data-testid="stPageLink"]:hover {{
            background-color: rgba(15, 23, 42, 0.75) !important; 
            border-color: transparent !important; 
            box-shadow: none !important;
        }}

        [data-testid="stPageLink"] p,
        [data-testid="stPageLink"] span,
        [data-testid="stPageLink"] a {{
            font-family: 'Noto Sans', 'Noto Sans Thai', 'Noto Sans JP', sans-serif !important;
            font-size: clamp(13px, 1.1vw, 16px) !important; 
            white-space: nowrap !important;
            text-align: center !important;
            line-height: 1.25 !important;
            color: #FFFFFF !important;
            transition: color 0.2s ease !important;
        }}

        .carbonlens-fixed-navbar [data-testid="stPageLink"]:hover p,
        .carbonlens-fixed-navbar [data-testid="stPageLink"]:hover span,
        .carbonlens-fixed-navbar [data-testid="stPageLink"]:hover a {{
            color: #FFFFFF !important; 
        }}

        /* ------------------------------------------------------------- */
        /* Raw HTML Dropdown architecture for About Us / Contact         */
        /* ------------------------------------------------------------- */

        .carbonlens-navbar-dropdown {{
            position: relative !important;
            display: inline-flex !important;
            align-items: center !important;
            justify-content: center !important;
            z-index: 999999 !important; 
        }}

        .carbonlens-navbar-dropdown-trigger {{
            display: inline-flex !important;
            align-items: center !important;
            justify-content: center !important;
            font-family: 'Noto Sans', 'Noto Sans Thai', 'Noto Sans JP', sans-serif !important;
            font-size: clamp(14px, 1.2vw, 17px) !important;
            white-space: normal !important;
            text-align: center !important;
            line-height: 1.25 !important;
            color: #FFFFFF !important;
            text-decoration: none !important;
            padding: 0.45rem 0.8rem !important;
            border-radius: 0 !important;
            transition: all 0.2s ease !important;
            margin: 0 !important;
            position: relative !important;
            z-index: 2 !important;
        }}

        .carbonlens-navbar-dropdown:hover .carbonlens-navbar-dropdown-trigger {{
            background-color: rgba(15, 23, 42, 0.75) !important;
            color: #FFFFFF !important;
        }}

        .carbonlens-navbar-dropdown-menu {{
            position: absolute !important;
            top: calc(100% + 5px) !important;
            left: 50% !important;
            transform: translateX(-50%) translateY(10px) !important;
            background-color: rgba(15, 23, 42, 0.94) !important;
            backdrop-filter: blur(10px) !important;
            -webkit-backdrop-filter: blur(10px) !important;
            border: 1px solid rgba(255, 255, 255, 0.08) !important;
            border-radius: 0 !important;
            box-shadow: 0 8px 24px rgba(0, 0, 0, 0.5) !important;
            padding: 0.5rem 0.4rem !important;
            min-width: 140px !important;
            opacity: 0 !important;
            pointer-events: none !important;
            visibility: hidden !important;
            transition: all 0.24s cubic-bezier(0.4, 0, 0.2, 1) !important;
            z-index: 999999 !important; 
        }}

        .carbonlens-navbar-dropdown-menu::before {{
            content: '' !important;
            position: absolute !important;
            top: -15px !important;
            left: -10px !important;
            right: -10px !important;
            height: 15px !important;
            background: transparent !important;
        }}

        .carbonlens-navbar-dropdown:hover .carbonlens-navbar-dropdown-menu {{
            opacity: 1 !important;
            visibility: visible !important;
            pointer-events: auto !important; 
            transform: translateX(-50%) translateY(0px) !important;
        }}

        .carbonlens-navbar-dropdown-menu a {{
            display: block !important;
            padding: 0.6rem 1.4rem !important;
            font-family: 'Noto Sans', 'Noto Sans Thai', 'Noto Sans JP', sans-serif !important;
            font-size: 18px !important;
            text-align: center !important;
            white-space: nowrap !important;
            color: #FFFFFF !important;
            text-decoration: none !important;
            border-radius: 0 !important;
            transition: all 0.2s ease !important;
        }}

        .carbonlens-navbar-dropdown-menu a:hover {{
            color: #FFFFFF !important;
            background-color: #0F7C54 !important;
        }}

        /* ------------------------------------------------------------- */
        /* Language Container & Compression Left Alignment               */
        /* ------------------------------------------------------------- */
        .carbonlens-lang-container {{
            display: flex !important;
            align-items: center !important;
            justify-content: center !important;
            height: 100% !important;
            width: 100% !important;
            position: relative !important;
            z-index: 10 !important;
        }}

        @media screen and (max-width: 900px) {{
            .carbonlens-fixed-navbar {{
                top: 0 !important;
                left: 0 !important;
                right: 0 !important;
            }}
            .carbonlens-fixed-navbar [data-testid="column"] {{
                justify-content: flex-start !important;
            }}
            .carbonlens-lang-container {{
                justify-content: flex-start !important;
            }}
        }}
        /* ------------------------------------------------------------- */
        /* Two-tier header                                               */
        /* Column order: 1 logo, 2-5 NAV_MENU,                          */
        /* 6 account (hidden while sign-in is off), 7 language.          */
        /* ------------------------------------------------------------- */
        .carbonlens-fixed-navbar, .carbonlens-fixed-navbar:hover {{
            display: grid !important;
            grid-template-columns: 1fr repeat(4, max-content) !important;
            grid-template-rows: auto auto !important;
            align-items: center !important;
            gap: 6px 8px !important;
            min-height: 0 !important;
            padding: 10px 40px 12px 40px !important;
            background-color: #040A14 !important;
            background-image:
                radial-gradient(70% 130% at 55% 125%, rgba(24, 160, 105, 0.42), rgba(24, 160, 105, 0) 65%),
                radial-gradient(35% 90% at 88% -10%, rgba(40, 110, 190, 0.35), rgba(40, 110, 190, 0) 70%),
                radial-gradient(rgba(150, 230, 193, 0.16) 1px, rgba(0, 0, 0, 0) 1.6px),
                linear-gradient(180deg, #02060E 0%, #0A1C30 100%) !important;
            background-size: auto, auto, 22px 22px, auto !important;
            border-bottom: 1px solid rgba(110, 220, 168, 0.35) !important;
            box-shadow: 0 10px 28px rgba(0, 0, 0, 0.45) !important;
        }}
        .carbonlens-fixed-navbar > [data-testid="stColumn"] {{ width: auto !important; min-width: 0 !important; flex: none !important; padding: 0 !important; }}
        .carbonlens-fixed-navbar > [data-testid="stColumn"]:nth-child(1) {{ grid-column: 1; grid-row: 1 / 3; justify-self: start; }}
        .carbonlens-fixed-navbar > [data-testid="stColumn"]:nth-child(n+2):nth-child(-n+5) {{ grid-row: 2; overflow: visible !important; }}
        .carbonlens-fixed-navbar > [data-testid="stColumn"]:nth-child(2) {{ grid-column: 2; }}
        .carbonlens-fixed-navbar > [data-testid="stColumn"]:nth-child(3) {{ grid-column: 3; }}
        .carbonlens-fixed-navbar > [data-testid="stColumn"]:nth-child(4) {{ grid-column: 4; }}
        .carbonlens-fixed-navbar > [data-testid="stColumn"]:nth-child(5) {{ grid-column: 5; }}
        [class*="st-key-menu_"] {{ position: relative; gap: 0 !important; width: max-content !important; }}
        [class*="st-key-sub_"] {{
            position: absolute !important; top: 100%; right: 0; z-index: 1000000;
            width: max-content !important; min-width: 260px; gap: 0 !important; padding: 6px 0;
            background: #0A1C30; border: 1px solid rgba(110, 220, 168, 0.35);
            box-shadow: 0 12px 28px rgba(0, 0, 0, 0.5);
            visibility: hidden; opacity: 0;
        }}
        @media (hover: hover) {{ [class*="st-key-menu_"]:hover [class*="st-key-sub_"] {{ visibility: visible; opacity: 1; }} }}
        [class*="st-key-menu_"]:has(a:focus-visible) [class*="st-key-sub_"] {{ visibility: visible; opacity: 1; }}
        [class*="st-key-sub_"] > div, [class*="st-key-sub_"] [data-testid="stPageLink"], [class*="st-key-sub_"] [data-testid="stPageLink"] a {{ width: 100% !important; margin: 0 !important; }}
        [class*="st-key-sub_"] [data-testid="stPageLink"] a {{ padding: 9px 18px !important; justify-content: flex-start !important; }}
        /* Touch screens cannot hover: a group's pages are listed on the page. */
        .st-key-subnav {{ display: none !important; margin-bottom: 20px; }}
        @media (hover: none) {{ .st-key-subnav {{ display: flex !important; }} }}
        .st-key-subnav [data-testid="stPageLink"] a {{ border: 1px solid rgba(255, 255, 255, 0.45); padding: 8px 14px !important; }}
        /* Streamlit clips the label to its line box, cutting off g and y. */
        .carbonlens-fixed-navbar [data-testid="stPageLink"] a > span {{ overflow: visible !important; }}
        .carbonlens-fixed-navbar [data-testid="stPageLink"], .carbonlens-fixed-navbar [data-testid="stPageLink"] a {{ border-radius: 0 !important; }}
        .carbonlens-fixed-navbar > [data-testid="stColumn"]:nth-child(6) {{ grid-column: 2 / 6; grid-row: 1; justify-self: end; margin-right: 68px !important; }}
        .carbonlens-fixed-navbar > [data-testid="stColumn"]:nth-child(7) {{ grid-column: 2 / 6; grid-row: 1; justify-self: end; width: 52px !important; border-left: 1px solid rgba(255, 255, 255, 0.35); padding-left: 8px !important; }}
        .carbonlens-fixed-navbar > [data-testid="stColumn"]:nth-child(6) [data-testid="stPageLink"] a {{
            justify-content: center !important;
            border: 1px solid rgba(255, 255, 255, 0.75) !important; padding: 8px 20px !important;
        }}
        .carbonlens-fixed-navbar > [data-testid="stColumn"]:nth-child(2) [data-testid="stPageLink"] a {{
            background: #0F7C54 !important; padding: 11px 20px !important;
        }}
        .carbonlens-fixed-navbar > [data-testid="stColumn"]:nth-child(2) [data-testid="stPageLink"] p {{ font-weight: 700 !important; }}
        /* The teal button is the menu entry only, not its submenu. */
        .carbonlens-fixed-navbar > [data-testid="stColumn"]:nth-child(2) [class*="st-key-sub_"] [data-testid="stPageLink"] a {{
            background: transparent !important; padding: 9px 18px !important;
        }}
        .carbonlens-fixed-navbar > [data-testid="stColumn"]:nth-child(2) [class*="st-key-sub_"] [data-testid="stPageLink"] p {{ font-weight: 400 !important; }}
        @media screen and (max-width: 1100px) {{
            .carbonlens-fixed-navbar, .carbonlens-fixed-navbar:hover {{
                display: flex !important; flex-wrap: wrap !important; justify-content: flex-start !important;
                padding: 8px 12px !important; gap: 4px 6px !important;
            }}
            .carbonlens-fixed-navbar::after {{ content: ""; order: 2; flex-basis: 100%; }}
            .carbonlens-fixed-navbar > [data-testid="stColumn"]:nth-child(n+2):nth-child(-n+5) {{ order: 3; }}
            .carbonlens-fixed-navbar > [data-testid="stColumn"]:nth-child(6) {{ order: 1; margin-left: auto !important; margin-right: 0 !important; }}
            .carbonlens-fixed-navbar > [data-testid="stColumn"]:nth-child(7) {{ order: 1; }}
            .carbonlens-fixed-navbar > [data-testid="stColumn"]:nth-child(1) img {{ height: 44px !important; }}
        }}
        @media screen and (max-width: 500px) {{
            .carbonlens-fixed-navbar, .carbonlens-fixed-navbar:hover {{ padding: 8px !important; gap: 4px !important; }}
            .carbonlens-fixed-navbar > [data-testid="stColumn"]:nth-child(1) img {{ height: 34px !important; }}
            .carbonlens-fixed-navbar > [data-testid="stColumn"]:nth-child(6) [data-testid="stPageLink"] a {{ padding: 6px 10px !important; }}
            .carbonlens-fixed-navbar > [data-testid="stColumn"]:nth-child(7) {{ width: 36px !important; border-left: 0; padding-left: 0 !important; }}
            .carbonlens-fixed-navbar > [data-testid="stColumn"]:nth-child(7) .goog-te-gadget-simple {{ padding: 4px !important; }}
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )

# ---------------------------------------------------------------------------
# Spacer helper
# ---------------------------------------------------------------------------
def spacer(px: int = 24) -> None:
    st.markdown(f"<div style='height:{px}px'></div>", unsafe_allow_html=True)

# ---------------------------------------------------------------------------
# Top navigation bar
# ---------------------------------------------------------------------------
def render_navbar(active: str = "") -> None:
    logo_b64 = _b64(LOGO_PATH)
    if logo_b64:
        logo_html = (
            '<a href="/" target="_self" style="display:inline-block; line-height:0;">'
            f'<img src="data:image/png;base64,{logo_b64}" style="height:64px; display:block; border-radius:4px;">'
            "</a>"
        )
    else:
        logo_html = (
            '<a href="/" target="_self" style="text-decoration:none; '
            'font-size:1.8rem; font-weight:800; color:#FFFFFF;">CarbonLens</a>'
        )

    st.markdown('<div id="carbonlens-navbar-marker"></div>', unsafe_allow_html=True)

    columns = st.columns([1.1, 2.2, 1.2, 1.6, 1.0, 1.0, 0.8])
    logo_col, menu_cols = columns[0], columns[1:1 + len(NAV_MENU)]
    account_col, lang_col = columns[-2:]

    with logo_col:
        st.markdown(logo_html, unsafe_allow_html=True)

    # IMPORTANT: these were raw <a href> links, which do a FULL page load.
    # A full load starts a new Streamlit session, and session_state is per
    # session -- so clicking "About Us" or "Sign in" silently logged the user
    # out. st.page_link navigates within the same session and keeps them
    # signed in. Styling is worth less than not losing the login.
    for index, (col, (label, target, children)) in enumerate(zip(menu_cols, NAV_MENU)):
        with col:
            with st.container(key=f"menu_{index}"):
                st.page_link(target, label=label)
                if children:
                    with st.container(key=f"sub_{index}"):
                        for child, page in children:
                            st.page_link(page, label=child)

    with account_col:
        if LOGIN_DISABLED:
            # No sign-in link: drop the column and let language take its place.
            st.markdown(
                "<style>"
                '.carbonlens-fixed-navbar > [data-testid="stColumn"]:nth-child(6) { display: none !important; }'
                '@media screen and (max-width: 1100px) { .carbonlens-fixed-navbar > [data-testid="stColumn"]:nth-child(7) { margin-left: auto !important; } }'
                "</style>",
                unsafe_allow_html=True,
            )
        else:
            signed_in_as = st.session_state.get(_SESSION_NAME_KEY) or st.session_state.get(
                _SESSION_USER_KEY
            )
            st.page_link(
                ACCOUNT_PAGE,
                label=signed_in_as if signed_in_as else "Sign in",
            )

    with lang_col:
        st.markdown(
            """
            <div class="carbonlens-lang-container">
                <div id="google_translate_element"></div>
            </div>
            """,
            unsafe_allow_html=True
        )

    components.html(_NAVBAR_FIX_SCRIPT + _GTRANSLATE_SCRIPT, height=0)

    for _, _, children in NAV_MENU:
        if active in [child for child, _ in children]:
            with st.container(key="subnav", horizontal=True):
                for child, page in children:
                    st.page_link(page, label=child)

# ---------------------------------------------------------------------------
# Hero banner (homepage only)
# ---------------------------------------------------------------------------
def _html(markup: str) -> str:
    """Join lines so Markdown never treats indented HTML as a code block."""
    return "".join(line.strip() + " " for line in markup.splitlines() if line.strip())


def render_hero(tags: list, headline: str, subheadline: str = "", video_path: Path = None) -> None:
    bg_b64 = _b64(HERO_BG_PATH)
    bg_image = "linear-gradient(to right, rgba(6,14,24,0.92) 0%, rgba(6,14,24,0.55) 55%, rgba(6,14,24,0.25) 100%)"
    if bg_b64:
        bg_image += f", url('data:image/jpeg;base64,{bg_b64}')"

    st.markdown(
        _html(f"""
        <style>
        html, body {{ margin: 0 !important; padding: 0 !important; overflow-x: hidden !important; }}
        [data-testid="stAppViewContainer"],
        [data-testid="stMain"],
        [data-testid="stMainBlockContainer"],
        [data-testid="stAppViewBlockContainer"],
        .block-container,
        section.main,
        section.main > div {{ max-width: none !important; margin: 0 !important; padding: 0 !important; }} .stApp [data-testid="stMain"] [data-testid="stMainBlockContainer"].block-container {{ padding: 0 !important; }} .stApp [data-testid="stMain"] [data-testid="stAppIframeResizerAnchor"] {{ padding: 0 !important; }}
        [data-testid="stVerticalBlock"] {{ gap: 0 !important; }}
        .st-key-hero {{
            background-color: #060E18;
            background-image: {bg_image};
            background-size: cover;
            background-position: center;
            min-height: 86vh;
            justify-content: center !important;
            box-sizing: border-box;
            padding: calc(var(--carbonlens-navbar-height, {CONTENT_TOP_OFFSET_PX}px) + 24px) clamp(20px, 5vw, 96px) 56px clamp(20px, 5vw, 96px);
        }}
        .st-key-hero [data-testid="stHorizontalBlock"] {{ align-items: center; gap: 48px; }}
        .st-key-hero .hero-headline {{ font-size: clamp(32px, 3.6vw, 56px); font-weight: 800; line-height: 1.25; color: #FFFFFF; margin-bottom: 20px; }}
        .st-key-hero .hero-tags {{ display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 20px; }}
        .st-key-hero .hero-tag {{ font-size: 14px; font-weight: 700; color: #FFFFFF; border: 1px solid rgba(255,255,255,0.45); background: rgba(6,14,24,0.55); padding: 6px 14px; }}
        .st-key-hero .hero-subheadline {{ font-size: clamp(16px, 1.3vw, 21px); line-height: 1.7; color: #FFFFFF; margin-bottom: 32px; }}
        .st-key-hero [data-testid="stPageLink"] a {{
            display: inline-flex !important; width: auto !important; border-radius: 0 !important;
            background: #B4560A !important; padding: 14px 28px !important;
        }}
        .st-key-hero_actions {{ margin-top: 28px; gap: 16px !important; align-items: center !important; }}
        .st-key-hero_actions [data-testid="stPageLink"], .st-key-hero_actions > div {{ margin: 0 !important; padding: 0 !important; }}
        .st-key-hero_actions [data-testid="stPageLink"] a {{ height: 54px; margin: 0 !important; align-items: center !important; box-sizing: border-box; }}
        .st-key-hero [data-testid="stPageLink"] a:hover {{ background: #944506 !important; }}
        .st-key-hero [data-testid="stPageLink"] a p {{ font-size: 18px !important; font-weight: 700 !important; color: #FFFFFF !important; white-space: normal !important; }}
        .st-key-hero_actions > div:nth-child(2) [data-testid="stPageLink"] a {{ background: #0F7C54 !important; }}
        .st-key-hero_actions > div:nth-child(2) [data-testid="stPageLink"] a:hover {{ background: #0B6242 !important; }}
        .st-key-hero video {{ width: 100%; aspect-ratio: 16 / 9; border-radius: 0 !important; background: #000; box-shadow: 0 12px 40px rgba(0,0,0,0.55); }}
        </style>
        """),
        unsafe_allow_html=True,
    )

    tags_html = "".join(f'<span class="hero-tag">{t}</span>' for t in tags)
    with st.container(key="hero"):
        left, right = st.columns([1, 1.1])
        with left:
            st.markdown(
                _html(f"""
                <div class="hero-headline">{headline}</div>
                <div class="hero-tags">{tags_html}</div>
                <div class="hero-subheadline">{subheadline}</div>
                """),
                unsafe_allow_html=True,
            )
            with st.container(horizontal=True, key="hero_actions"):
                st.page_link("pages/1_Emission_Calculation.py", label="Try Footprint Calculation \u2192", width="content")
                st.page_link(CONTACT_PAGE, label="Contact Us", width="content")
        with right:
            if video_path and video_path.exists():
                st.video(str(video_path))


# ---------------------------------------------------------------------------
# Team list (Contact page): one member per row
# ---------------------------------------------------------------------------
# Add more information to a member by appending strings to "details".
TEAM = [
    {"photo": "thanapat", "name": "Thanapat Wattanaserarat", "role": "CEO, Researcher",
     "focus": "Founder \u2022 Carbon Specialist", "school": "Tohoku University",
     "details": ["PhD Researcher \u2022 Carbon Capture \u2022 LCA \u2022 CFD"]},
    {"photo": "nathapol", "name": "Nathapol Siriphokkul", "role": "CTO, Researcher",
     "focus": "IoT \u2022 Front-end", "school": "Tohoku University",
     "details": ["MEMS Researcher \u2022 Sensors \u2022 Coding \u2022 Integration"]},
    {"photo": "jakkradul", "name": "Jakkradul Suwanrungruang", "role": "CTO, Entrepreneur",
     "focus": "Mathematical Model \u2022 Back-end", "school": "Tohoku University",
     "details": ["Thailand Physics Olympiad Gold Medalist \u2022 Quantitative Analysis \u2022 Startup"]},
    {"photo": "poonyanin", "name": "Poonyanin Boonson", "role": "CMO, Entrepreneur",
     "focus": "Business \u2022 Thai\u2013Japanese Coordination", "school": "Thai-Nichi Institute of Technology",
     "details": ["Business \u2022 Marketing \u2022 Japanese Communication"]},
    {"photo": "phichamon", "name": "Phichamon Tangsuksirichit", "role": "COO, Entrepreneur",
     "focus": "AI \u2022 Carbon Regulations", "school": "Thai-Nichi Institute of Technology",
     "details": ["Autonomous Vehicle & MPC Research \u2022 AI Control \u2022 Robotics"]},
    {"photo": "mizuki", "name": "Mizuki Kando", "role": "Agricultural Specialist",
     "focus": "Agriculture \u2022 International Coordination", "school": "Tohoku University",
     "details": ["Agricultural Expertise \u2022 International Communication"]},
]


def render_team() -> None:
    rows = []
    for member in TEAM:
        photo = _b64(ASSETS_DIR / "team" / f"{member['photo']}.jpg")
        img = f'<img src="data:image/jpeg;base64,{photo}" alt="{member["name"]}">' if photo else ""
        details = "".join(f"<div class='team-detail'>{d}</div>" for d in member["details"])
        rows.append(_html(f"""
        <div class="team-row">
          {img}
          <div>
            <div class="team-role">{member["role"]}</div>
            <div class="team-name">{member["name"]}</div>
            <div class="team-focus">{member["focus"]}</div>
            <div class="team-school">{member["school"]}</div>
            {details}
          </div>
        </div>
        """))
    st.markdown(
        _html("""
        <style>
        .team { max-width: 860px; margin: 24px auto 64px auto; }
        .team .team-title { font-size: 32px; font-weight: 700; color: #FFFFFF; margin-bottom: 20px; }
        .team .team-row { display: flex; gap: 28px; align-items: flex-start; padding: 24px; margin-bottom: 16px;
            background: rgba(10, 28, 48, 0.88); border: 1px solid rgba(110, 220, 168, 0.28); }
        .team .team-row img { width: 168px; height: 168px; object-fit: cover; flex: none; }
        .team .team-role { font-size: 14px; font-weight: 700; color: #6EDCA8; line-height: 1.5; }
        .team .team-name { font-size: 22px; font-weight: 700; color: #FFFFFF; line-height: 1.4; }
        .team .team-focus { font-size: 16px; color: #FFFFFF; line-height: 1.6; margin-top: 4px; }
        .team .team-school, .team .team-detail { font-size: 14px; color: #B9C7D6; line-height: 1.6; }
        .team .team-detail { margin-top: 8px; }
        @media screen and (max-width: 600px) {
            .team { width: calc(100vw - 40px); margin-left: 50%; transform: translateX(-50%); } .team .team-row { flex-direction: column; gap: 16px; padding: 20px; }
        }
        </style>
        """)
        + '<div class="team"><div class="team-title">Our Team</div>' + "".join(rows) + "</div>",
        unsafe_allow_html=True,
    )


# Shared by the light sections below the hero. The doubled selector
# (.stMarkdown .cl-light) outranks the global white-text rules above.
_SECTION_CSS = """
<style>
.cl-section { width: 100%; box-sizing: border-box; padding: 64px clamp(20px, 5vw, 96px); }
.cl-white { background: #FFFFFF; }
.cl-teal { background: #E6F4EE; }
.stMarkdown .cl-light, .stMarkdown .cl-light * { color: #123A2F !important; font-size: 16px; }
.stMarkdown .cl-light .cl-title { font-size: 32px; font-weight: 800; text-align: center; line-height: 1.3; margin-bottom: 8px; }
.stMarkdown .cl-light .cl-rule { width: 56px; height: 4px; background: #0F7C54; margin: 0 auto 36px auto; }
</style>
"""

_ICONS = {
    "factory": '<path d="M3 21V9l6 4V9l6 4V4h6v17H3z"/>',
    "box": '<path d="M3 7l9-4 9 4v10l-9 4-9-4V7zm0 0l9 4 9-4m-9 4v10"/>',
    "truck": '<path d="M2 6h12v10H2zM14 10h4l4 3v3h-8M6 19a2 2 0 1 0 0-4 2 2 0 0 0 0 4zm11 0a2 2 0 1 0 0-4 2 2 0 0 0 0 4z"/>',
    "building": '<path d="M4 21V3h11v18M15 9h5v12M2 21h20M7 7h2m2 0h1M7 11h2m2 0h1M7 15h2m2 0h1"/>',
    "calculator": '<path d="M5 3h14v18H5zM8 6h8v3H8zM8 13h.5M12 13h.5M16 13h.5M8 17h.5M12 17h.5M16 17h.5"/>',
    "report": '<path d="M6 3h9l4 4v14H6zM15 3v4h4M9 17v-3m4 3v-6m3 6v-4"/>',
    "link": '<path d="M10 14a4 4 0 0 0 6 0l3-3a4 4 0 0 0-6-6l-1 1M14 10a4 4 0 0 0-6 0l-3 3a4 4 0 0 0 6 6l1-1"/>',
}


def _icon(name: str, size: int = 32) -> str:
    return (
        f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" '
        'stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" '
        f'stroke-linecap="round">{_ICONS.get(name, "")}</svg>'
    )


def render_logo_strip(title: str, folder: str) -> None:
    """A white row of event/organisation images taken from assets/<folder>."""
    cells = "".join(
        f'<div class="cl-logo"><img src="{_image_src(f"{folder}/{path.name}")}" alt="{title}"></div>'
        for path in sorted((ASSETS_DIR / folder).glob("*.png"))
    )
    if not cells:
        return
    st.markdown(
        _html(_SECTION_CSS + f"""
        <style>
        .cl-logos {{ display: flex; flex-wrap: wrap; justify-content: center; }}
        .cl-logo {{ width: 200px; height: 112px; display: flex; align-items: center; justify-content: center; border: 1px solid #C9DED6; margin: 0 -1px -1px 0; padding: 10px; box-sizing: border-box; background: #FFFFFF; }}
        .cl-logo img {{ max-width: 100%; max-height: 90px; object-fit: contain; }}
        @media screen and (max-width: 600px) {{ .cl-logo {{ width: 50%; height: 96px; }} }}
        </style>
        <div class="cl-section cl-white cl-light">
        <div class="cl-title">{title}</div><div class="cl-rule"></div>
        <div class="cl-logos">{cells}</div>
        </div>
        """),
        unsafe_allow_html=True,
    )


def render_infographic() -> None:
    """Business strategy as three numbered columns with 3D illustrations."""
    def column(number, title, image, alt, caption, bullets):
        items = "".join(f"<li>{b}</li>" for b in bullets)
        return (f'<div class="bs-col"><div class="bs-num">{number}</div>'
                f'<div class="bs-col-title">{title}</div>'
                f'<img src="{_image_src(f"infographic/{image}.png")}" alt="{alt}">'
                f'<div class="bs-caption">{caption}</div><ul>{items}</ul></div>')

    later = '<span class="bs-tag">next</span>'
    columns = (
        column("01", "Turn monthly records into product footprints", "footprint",
               "Documents, a factory and a footprint split into three parts",
               "From materials and energy through to end of life",
               ["Register each product and what one unit uses",
                "Enter one month of production, materials, energy and sales",
                "Get a footprint per product and per buyer",
                "Add transport, packaging, waste, product use and end of life",
                "Keep bills and receipts with each month"])
        + column("02", "Answer your buyer's Scope 3 request", "loop",
                 "A loop from buyer to factory to calculation to report and back",
                 "Buyer asks, factory enters, we calculate, report returns",
                 ["For mid-size exporting manufacturers: auto parts, electronics, packaging, food, metal",
                  "Large buyers compare suppliers per unit (demo emission factors)",
                  "Download the report for your buyer",
                  "Charts by source, product, buyer and month"])
        + column("03", "One partner from setup to support", "service",
                 "A factory surrounded by records, meters, goods, transport and people",
                 "Setup, subscription, then expert help",
                 ["One-time setup: your products and recipes",
                  "Base subscription: your carbon database and monthly reports",
                  f"Prepaid expert support on carbon rules and CBAM {later}",
                  f"Meter and ERP connection and automation {later}"])
    )
    st.markdown(
        _html(_SECTION_CSS + f"""
        <style>
        .bs-wrap {{ max-width: 1280px; margin: 0 auto; }}
        .stMarkdown .cl-light .bs-lead {{ font-size: 17px; line-height: 1.7; max-width: 74ch; margin: 0 auto 48px auto; text-align: center; }}
        .bs-grid {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 28px; }}
        .bs-col {{ display: flex; flex-direction: column; text-align: center; }}
        .stMarkdown .cl-light .bs-num {{ align-self: center; font-size: 52px; font-weight: 800; line-height: 1.1; color: #0F7C54 !important; border-bottom: 4px solid #0F7C54; margin-bottom: 16px; }}
        .stMarkdown .cl-light .bs-col-title {{ font-size: 21px; font-weight: 800; line-height: 1.4; min-height: 60px; text-wrap: balance; }}
        .bs-col img {{ width: 100%; aspect-ratio: 4 / 3; object-fit: contain; margin: 8px 0; }}
        .stMarkdown .cl-light .bs-caption {{ font-size: 17px; font-weight: 800; line-height: 1.5; min-height: 52px; color: #0F7C54 !important; margin-bottom: 16px; text-wrap: balance; }}
        .stMarkdown .cl-light .bs-col ul {{ flex: 1; margin: 0; background: #FFFFFF; text-align: left; padding: 22px 24px 22px 42px; box-shadow: 0 14px 32px rgba(11, 59, 51,0.12); }}
        .stMarkdown .cl-light .bs-col li {{ font-size: 15px; line-height: 1.65; margin: 0 0 10px 0; }}
        .stMarkdown .cl-light .bs-col li::marker {{ color: #0F7C54; }}
        .stMarkdown .cl-light .bs-tag {{ font-size: 12px; font-weight: 700; border: 1px dashed #0F7C54; padding: 1px 7px; margin-left: 6px; white-space: nowrap; }}
        @media screen and (max-width: 900px) {{
            .bs-grid {{ grid-template-columns: 1fr; gap: 48px; max-width: 520px; margin: 0 auto; }}
            .stMarkdown .cl-light .bs-col-title, .stMarkdown .cl-light .bs-caption {{ min-height: 0; }}
        }}
        </style>
        <div class="cl-section cl-teal cl-light">
        <div class="bs-wrap">
        <div class="cl-title">Our Business Strategy</div><div class="cl-rule"></div>
        <div class="bs-lead">We follow a product from raw materials to end of life. Large buyers need that data from their suppliers for Scope 3, and the EU's carbon border charge (CBAM) now reaches imports such as steel and aluminium. We start with mid-size manufacturers that export.</div>
        <div class="bs-grid">{columns}</div>
        </div>
        </div>
        """),
        unsafe_allow_html=True,
    )


def render_quick_link_card(column, label_top: str, title: str, target: str) -> None:
    with column:
        st.markdown(
            f"""
            <div style="border:1px solid #E5E7EB; border-radius:6px; overflow:hidden;">
                <div style="background:#F3F4F6; padding:0.6rem 1rem; font-weight:700;
                            letter-spacing:0.03em; color:#374151; font-size:0.95rem;">
                    {label_top}
                </div>
                <div style="padding:1.4rem 1rem;">
                    <div style="font-weight:600; color:#1F2937; font-size:1.15rem;">{title}</div>
                </div>
                <div style="height:6px; background:#0F7C54;"></div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.page_link(target, label=f"Open {title}")

# ---------------------------------------------------------------------------
# Card carousel (large image cards with title/description/CTA, plus
# prev/next arrows once there are more cards than fit on one row)
# ---------------------------------------------------------------------------

def _slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _image_src(image: str) -> str:
    """
    Resolve a card image reference to something usable as a CSS
    background-image url(). Accepts either:
      - an http(s) URL, used as-is
      - a filename relative to ASSETS_DIR, base64-embedded the same way
        the logo/hero background already are elsewhere in this file
    Returns "" if a local file doesn't exist, so callers can fall back
    to a plain gradient instead of a broken image.
    """
    if isinstance(image, str) and image.startswith(("http://", "https://")):
        return image
    path = ASSETS_DIR / image
    b64 = _b64(path)
    if not b64:
        return ""
    suffix = path.suffix.lower().lstrip(".")
    mime = "jpeg" if suffix in ("jpg", "jpeg") else (suffix or "png")
    return f"data:image/{mime};base64,{b64}"


# JS template for the carousel's prev/next buttons. Rendered as a plain
# (non-f) string with a __CID__ placeholder swapped in via .replace(),
# same convention as _NAVBAR_FIX_SCRIPT above — avoids f-string brace
# escaping entirely. This has to run inside components.html's iframe and
# reach into window.parent.document, exactly like the navbar script does,
# because <script> tags inserted via st.markdown()/innerHTML never
# execute in the browser — components.html is the only place in a
# Streamlit app that can attach real event listeners to the actual page.
_CAROUSEL_SCRIPT_TEMPLATE = """
<script>
(function() {
    function attach() {
        try {
            var doc = window.parent.document;
            var track = doc.getElementById('carousel-track-__CID__');
            var prevBtn = doc.getElementById('carousel-prev-__CID__');
            var nextBtn = doc.getElementById('carousel-next-__CID__');
            if (!track || !prevBtn || !nextBtn) { return; }
            if (track.__carouselWired) { return; }
            track.__carouselWired = true;

            function step() {
                var firstCard = track.querySelector('.carousel-card');
                var gap = parseFloat(window.parent.getComputedStyle(track).columnGap) || 24;
                return firstCard ? (firstCard.offsetWidth + gap) : 300;
            }

            function updateButtons() {
                var maxScroll = track.scrollWidth - track.clientWidth;
                if (maxScroll <= 4) {
                    prevBtn.style.display = 'none';
                    nextBtn.style.display = 'none';
                    return;
                }
                prevBtn.style.display = '';
                nextBtn.style.display = '';
                prevBtn.style.opacity = track.scrollLeft <= 4 ? '0.35' : '1';
                prevBtn.style.pointerEvents = track.scrollLeft <= 4 ? 'none' : 'auto';
                nextBtn.style.opacity = track.scrollLeft >= maxScroll - 4 ? '0.35' : '1';
                nextBtn.style.pointerEvents = track.scrollLeft >= maxScroll - 4 ? 'none' : 'auto';
            }

            prevBtn.addEventListener('click', function() {
                track.scrollBy({ left: -step(), behavior: 'smooth' });
            });
            nextBtn.addEventListener('click', function() {
                track.scrollBy({ left: step(), behavior: 'smooth' });
            });
            track.addEventListener('scroll', updateButtons, { passive: true });
            window.parent.addEventListener('resize', updateButtons);

            updateButtons();

            track.addEventListener('click', function(event) {
                var card = event.target.closest('a.carousel-card');
                if (!card || event.ctrlKey || event.metaKey || event.shiftKey) { return; }
                var path = card.getAttribute('href');
                var links = doc.querySelectorAll('.carbonlens-fixed-navbar a[href]');
                for (var i = 0; i < links.length; i++) {
                    if (new URL(links[i].href).pathname.endsWith(path)) {
                        event.preventDefault();
                        event.stopPropagation();
                        links[i].click();
                        return;
                    }
                }
            }, true);
        } catch (e) {
            /* ignore */
        }
    }

    attach();
    setTimeout(attach, 50);
    setTimeout(attach, 300);
    setTimeout(attach, 1000);
})();
</script>
"""


def render_card_carousel(section_title: str, cards: list, carousel_id: str = None) -> None:
    """
    A white section with a horizontally scrolling row of square-cornered
    feature cards and prev/next arrows.

    `cards` is a list of dicts, each with:
        image       - filename under assets/ (teal panel if missing)
        title       - card headline
        description - 1-2 sentence summary
        link        - page URL such as "/Products"
        link_text   - optional, defaults to "Read more"
    """
    cid = carousel_id or f"{_slugify(section_title)}-{uuid.uuid4().hex[:6]}"

    def chevron(path, size=18):
        return (f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
                f'stroke-width="2.2"><path d="{path}"/></svg>')

    def background(card):
        src = _image_src(card.get("image", ""))
        shade = "linear-gradient(to bottom, rgba(6,14,24,0) 35%, rgba(6,14,24,0.94) 82%)"
        return f"background-image: {shade}, url('{src}');" if src else ""

    cards_html = "".join(
        _html(f"""
        <a class="carousel-card" href="{card.get('link', '/')}" target="_self" style="{background(card)}">
        <div class="carousel-card-body">
        <div class="carousel-card-title">{card.get('title', '')}</div>
        <div class="carousel-card-desc">{card.get('description', '')}</div>
        <div class="carousel-card-cta">{card.get('link_text', 'Read more')} {chevron('M4 12h15M13 6l6 6-6 6', 16)}</div>
        </div>
        </a>
        """)
        for card in cards
    )
    st.markdown(
        _html(_SECTION_CSS + f"""
        <style>
        .carousel-head {{ display: flex; justify-content: flex-end; gap: 8px; margin-bottom: 16px; }}
        .stMarkdown .cl-light .carousel-arrow-btn {{ width: 44px; height: 44px; border: 1px solid #0F7C54; color: #0F7C54 !important; font-size: 24px; display: flex; align-items: center; justify-content: center; cursor: pointer; }}
        .stMarkdown .cl-light .carousel-arrow-btn:hover {{ background: #E6F4EE; }}
        .carousel-track-{cid} {{ display: flex; gap: 24px; overflow-x: auto; scroll-snap-type: x mandatory; scrollbar-width: none; padding: 4px 0 12px 0; }}
        .carousel-track-{cid}::-webkit-scrollbar {{ display: none; }}
        .stMarkdown .cl-light a.carousel-card {{ flex: 0 0 calc((100% - 48px) / 3); min-width: 280px; aspect-ratio: 1 / 1; display: flex; flex-direction: column; justify-content: flex-end; background-color: #125A49; background-size: cover; background-position: center; text-decoration: none; scroll-snap-align: start; box-sizing: border-box; transition: transform 0.25s ease, box-shadow 0.25s ease; }}
        .stMarkdown .cl-light a.carousel-card:hover {{ transform: translateY(-4px); box-shadow: 0 14px 30px rgba(6,14,24,0.30); }}
        .stMarkdown .cl-light a.carousel-card:focus-visible {{ outline: 3px solid #0F7C54; outline-offset: 2px; }}
        .stMarkdown .cl-light a.carousel-card * {{ color: #FFFFFF !important; }}
        .carousel-card-body {{ padding: 24px; }}
        .stMarkdown .cl-light .carousel-card-title {{ font-size: 24px; font-weight: 800; margin-bottom: 6px; }}
        .stMarkdown .cl-light .carousel-card-desc {{ font-size: 15px; line-height: 1.55; margin-bottom: 12px; }}
        .stMarkdown .cl-light .carousel-card-cta {{ font-size: 15px; font-weight: 700; }}
        .carousel-card-cta svg {{ vertical-align: -3px; }}
        @media screen and (max-width: 900px) {{ .stMarkdown .cl-light a.carousel-card {{ flex: 0 0 85%; }} }}
        </style>
        <div class="cl-section cl-white cl-light">
        <div class="cl-title">{section_title}</div><div class="cl-rule"></div>
        <div class="carousel-head">
        <div class="carousel-arrow-btn" id="carousel-prev-{cid}">{chevron('M15 5l-7 7 7 7')}</div>
        <div class="carousel-arrow-btn" id="carousel-next-{cid}">{chevron('M9 5l7 7-7 7')}</div>
        </div>
        <div class="carousel-track-{cid}" id="carousel-track-{cid}">{cards_html}</div>
        </div>
        """),
        unsafe_allow_html=True,
    )

    components.html(
        _CAROUSEL_SCRIPT_TEMPLATE.replace("__CID__", cid),
        height=0,
    )

# ---------------------------------------------------------------------------
# Flip card (e.g. an interactive business card)
# ---------------------------------------------------------------------------

def _find_asset(relative_stem: str):
    """
    Given a path stem relative to ASSETS_DIR (no extension), return the
    first matching file found across common image extensions, or None.
    Lets callers say "business_card/card_front" without knowing/caring
    whether the actual file is .png, .jpg, .jpeg, or .webp.
    """
    for ext in (".png", ".jpg", ".jpeg", ".webp"):
        candidate = ASSETS_DIR / f"{relative_stem}{ext}"
        if candidate.exists():
            return candidate
    return None


def _asset_data_uri(relative_stem: str) -> str:
    path = _find_asset(relative_stem)
    if not path:
        return ""
    b64 = _b64(path)
    if not b64:
        return ""
    suffix = path.suffix.lower().lstrip(".")
    mime = "jpeg" if suffix in ("jpg", "jpeg") else suffix
    return f"data:image/{mime};base64,{b64}"


def render_flip_card(
    front_image: str = "business_card/card_front",
    back_image: str = "business_card/card_back",
    width_px: int = 420,
    hint_text: str = "Click to flip",
) -> None:
    """
    A click-to-flip business card, centered on the page. Uses a hidden
    checkbox + CSS :checked sibling selector to drive the 3D flip.
    """
    front_src = _asset_data_uri(front_image)
    back_src = _asset_data_uri(back_image)

    front_bg = (
        f"background-image: url('{front_src}');"
        if front_src
        else "background-image: linear-gradient(135deg, #1F4E3D, #0e1117);"
    )
    back_bg = (
        f"background-image: url('{back_src}');"
        if back_src
        else "background-image: linear-gradient(135deg, #0e1117, #1F4E3D);"
    )

    st.markdown(
        f"""
        <style>
        .flip-card-wrap {{
            display: flex;
            flex-direction: column;
            align-items: center;
            margin-top: 3rem;       /* Keeps the top spacing */
            margin-bottom: 0.5rem;  /* Reduces the bottom spacing */
        }}

        .flip-card-checkbox {{
            display: none;
        }}

        .flip-card-scene {{
            perspective: 1600px;
            width: {width_px}px;
            max-width: 90vw;
            aspect-ratio: 7 / 4;
            cursor: pointer;
            display: block;
        }}

        .flip-card-inner {{
            position: relative;
            width: 100%;
            height: 100%;
            transition: transform 0.7s cubic-bezier(0.4, 0.2, 0.2, 1);
            transform-style: preserve-3d;
        }}

        .flip-card-checkbox:checked ~ .flip-card-scene .flip-card-inner {{
            transform: rotateX(180deg);
        }}

        .flip-card-face {{
            position: absolute;
            inset: 0;
            backface-visibility: hidden;
            border-radius: 20px;
            background-size: cover;
            background-position: center;
            box-shadow: 0 10px 30px rgba(0, 0, 0, 0.4);
            border: 1px solid rgba(255, 255, 255, 0.08);
        }}

        .flip-card-front {{
            {front_bg}
            transform: rotateX(0deg);
        }}

        .flip-card-back {{
            {back_bg}
            transform: rotateX(180deg);
        }}

        .flip-card-hint {{
            margin-top: 1rem;
            font-family: 'Noto Sans', 'Noto Sans Thai', 'Noto Sans JP', sans-serif;
            color: #9CA3AF;
            font-size: 0.6rem;
            letter-spacing: 0.02em;
        }}
        </style>

        <div class="flip-card-wrap">
            <input type="checkbox" id="bizcard-flip-toggle" class="flip-card-checkbox">
            <label for="bizcard-flip-toggle" class="flip-card-scene">
                <div class="flip-card-inner">
                    <div class="flip-card-face flip-card-front"></div>
                    <div class="flip-card-face flip-card-back"></div>
                </div>
            </label>
            <div class="flip-card-hint">{hint_text}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )