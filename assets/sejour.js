/* Sélecteur de dates de séjour — commun à SnowFinder et MountainSummer.
 * Ajoute une barre « Vos dates » et complète tous les liens Booking / Expedia (liens CJ) de la page
 * avec les dates et le nombre de voyageurs : le visiteur arrive directement sur des prix.
 * Réglages (attributs du <script>) : data-season="winter|summer", data-accent="#couleur".
 * Les liens d'origine ne sont jamais perdus : sans dates valides, ils restent tels quels.
 */
(function () {
  "use strict";
  try {
    if (window.__sejourLoaded) return;
    window.__sejourLoaded = true;

    var me = document.currentScript || document.querySelector("script[src*='sejour.js']");
    var SEASON = (me && me.getAttribute("data-season")) || "winter";
    var ACCENT = (me && me.getAttribute("data-accent")) || "#ff7a1a";
    var EN = String(document.documentElement.getAttribute("lang") || "fr").toLowerCase().indexOf("en") === 0;
    var KEY = "sej_v1_" + SEASON;
    var T = EN
      ? { h: "Your stay dates", a: "Arrival", d: "Departure", n: "Guests", note: "Booking and Expedia open with these dates and show real prices.", g1: "1 guest", gn: " guests" }
      : { h: "Vos dates de séjour", a: "Arrivée", d: "Départ", n: "Voyageurs", note: "Booking et Expedia s'ouvrent avec ces dates et affichent les vrais prix.", g1: "1 voyageur", gn: " voyageurs" };

    function pad(n) { return (n < 10 ? "0" : "") + n; }
    function iso(d) { return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate()); }
    function parse(s) { var m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s || ""); return m ? new Date(+m[1], +m[2] - 1, +m[3]) : null; }
    function addDays(d, n) { var x = new Date(d.getTime()); x.setDate(x.getDate() + n); return x; }
    function today() { var t = new Date(); t.setHours(0, 0, 0, 0); return t; }
    function saturdayOnOrAfter(d) { return addDays(d, (6 - d.getDay() + 7) % 7); }

    // Dates par défaut : un samedi à au moins 14 jours, 7 nuits ; hors saison, début de la prochaine saison.
    function defaults() {
      var t = today(), m = t.getMonth() + 1, y = t.getFullYear(), start;
      if (SEASON === "summer") {
        if (m >= 5 && m <= 8) start = saturdayOnOrAfter(addDays(t, 14));
        else start = saturdayOnOrAfter(new Date(m >= 9 ? y + 1 : y, 6, 4));
        if (start.getMonth() > 8) start = saturdayOnOrAfter(new Date(start.getFullYear() + 1, 6, 4));
      } else {
        if (m >= 12 || m <= 3) start = saturdayOnOrAfter(addDays(t, 14));
        else start = saturdayOnOrAfter(new Date(m >= 5 ? y : y - 1, 11, 19));
        if (start.getMonth() >= 4 && start.getMonth() <= 10) start = saturdayOnOrAfter(new Date(y, 11, 19));
      }
      return { a: iso(start), d: iso(addDays(start, 7)), n: 2 };
    }
    function load() {
      var def = defaults();
      try {
        var s = JSON.parse(localStorage.getItem(KEY) || "null");
        if (s && parse(s.a) && parse(s.d) && parse(s.a) >= today() && parse(s.d) > parse(s.a) && s.n >= 1 && s.n <= 12) return s;
      } catch (e) { }
      return def;
    }
    function save(s) { try { localStorage.setItem(KEY, JSON.stringify(s)); } catch (e) { } }

    var S = load();

    // ── Réécriture des liens CJ ─────────────────────────────────────────────
    function decorate(target, s) {
      var u;
      try { u = new URL(target); } catch (e) { return null; }
      var h = u.hostname;
      if (/booking\.com$/.test(h)) {
        u.searchParams.set("checkin", s.a); u.searchParams.set("checkout", s.d);
        u.searchParams.set("group_adults", String(s.n)); u.searchParams.set("no_rooms", "1"); u.searchParams.set("group_children", "0");
      } else if (/expedia\.[a-z.]+$/.test(h)) {
        u.searchParams.set("startDate", s.a); u.searchParams.set("endDate", s.d); u.searchParams.set("adults", String(s.n)); if (u.searchParams.has("NumAdult1")) u.searchParams.set("NumAdult1", String(s.n));
      } else return null;
      return u.toString();
    }
    function apply() {
      var links = document.querySelectorAll("a[href*='tkqlhce.com'], a[href*='jdoqocy.com']");
      [].forEach.call(links, function (a) {
        var orig = a.getAttribute("data-sej0");
        if (orig === null) { orig = a.getAttribute("href") || ""; a.setAttribute("data-sej0", orig); }
        var m = /([?&]url=)([^&]+)/.exec(orig);
        if (!m) return;
        var target;
        try { target = decodeURIComponent(m[2]); } catch (e) { return; }
        var out = decorate(target, S);
        if (!out) return;
        a.setAttribute("href", orig.replace(m[0], m[1] + encodeURIComponent(out)));
      });
    }

    // ── Barre « Vos dates » ─────────────────────────────────────────────────
    var css = document.createElement("style");
    css.textContent =
      ".sej{box-sizing:border-box;background:#fff;border:1.5px solid " + ACCENT + ";border-radius:14px;padding:12px 14px;margin:0 0 12px;font-family:'DM Sans',-apple-system,sans-serif;color:#22303e}" +
      ".sej *{box-sizing:border-box}" +
      ".sej-h{font-weight:800;font-size:.86rem;margin-bottom:8px}" +
      ".sej-row{display:grid;grid-template-columns:1fr 1fr;gap:8px}" +
      ".sej-f{display:flex;flex-direction:column;gap:3px;font-size:.68rem;font-weight:700;text-transform:uppercase;letter-spacing:.04em;color:#5b6b7b;min-width:0}" +
      ".sej-f input,.sej-f select{width:100%;min-width:0;font:inherit;font-size:.92rem;font-weight:600;text-transform:none;letter-spacing:0;color:#22303e;background:#f6f8fa;border:1px solid #d3dfeb;border-radius:9px;padding:8px 8px;height:40px}" +
      ".sej-f.n{grid-column:1 / -1}" +
      ".sej-note{font-size:.66rem;color:#6b7a89;margin-top:8px;line-height:1.3}";
    document.head.appendChild(css);

    function nights() { return Math.round((parse(S.d) - parse(S.a)) / 86400000); }
    function build() {
      var box = document.createElement("div");
      box.className = "sej"; box.id = "sej-bar";
      var opts = "";
      for (var i = 1; i <= 10; i++) opts += '<option value="' + i + '"' + (i === S.n ? " selected" : "") + ">" + (i === 1 ? T.g1 : i + T.gn) + "</option>";
      box.innerHTML = '<div class="sej-h">📅 ' + T.h + '</div><div class="sej-row">' +
        '<label class="sej-f">' + T.a + '<input type="date" id="sej-a" value="' + S.a + '" min="' + iso(today()) + '"></label>' +
        '<label class="sej-f">' + T.d + '<input type="date" id="sej-d" value="' + S.d + '" min="' + iso(addDays(parse(S.a), 1)) + '"></label>' +
        '<label class="sej-f n">' + T.n + '<select id="sej-n">' + opts + "</select></label></div>" +
        '<div class="sej-note">' + T.note + "</div>";
      var ia = box.querySelector("#sej-a"), id = box.querySelector("#sej-d"), sn = box.querySelector("#sej-n");
      function sync(fromArrival) {
        var a = parse(ia.value), d = parse(id.value);
        if (!a) return;
        if (fromArrival || !d || d <= a) { var keep = Math.max(1, nights() || 7); d = addDays(a, keep); id.value = iso(d); }
        id.min = iso(addDays(a, 1));
        S = { a: ia.value, d: id.value, n: parseInt(sn.value, 10) || 2 };
        save(S); apply();
      }
      ia.addEventListener("change", function () { sync(true); });
      id.addEventListener("change", function () { sync(false); });
      sn.addEventListener("change", function () { sync(false); });
      return box;
    }

    function place(bar) {
      if (!document.querySelector(".heb-list,.booking-cta,.sfo-stay,.fx-hero")) return false;   // seulement pages hébergement, fiches, articles et duels
      var anchor = document.querySelector(".heb-list")                // MountainSummer : page Hébergement
        || document.querySelector(".booking-cta")                       // SnowFinder : fiche station
        || document.querySelector(".sfo-stay");                         // SnowFinder : articles et duels
      if (!anchor) {                                                    // MountainSummer : bloc « Où dormir » (bouton hébergements)
        var btn = document.querySelector("a.btn[href*='tkqlhce.com']");
        anchor = btn && (btn.closest("div,section,aside") || null);
      }
      if (!anchor) anchor = document.querySelector(".ads-page-main > *");   // pages avec bons plans sur les côtés : en tête du contenu
      if (!anchor) anchor = document.querySelector(".ad-box");          // sinon : encarts bons plans
      if (!anchor) {
        var first = document.querySelector("a[href*='tkqlhce.com']");
        if (!first) return false;
        anchor = first.closest("div,section,aside") || first;
      }
      anchor.parentNode.insertBefore(bar, anchor);
      return true;
    }

    var done = false, timer = null;
    function init() {
      apply();
      if (!done && !document.getElementById("sej-bar")) {
        var bar = build();
        if (place(bar)) done = true;
      }
    }
    function schedule() { clearTimeout(timer); timer = setTimeout(init, 120); }

    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
    // Les encarts sont parfois ajoutés après coup : on réapplique quand la page change.
    if (window.MutationObserver) new MutationObserver(schedule).observe(document.body || document.documentElement, { childList: true, subtree: true });
    setTimeout(init, 1500);
  } catch (e) { }
})();
