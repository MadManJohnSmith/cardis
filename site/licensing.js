/* Commercial licensing inquiry form handler for licensing.html and es/licensing.html.
   Plain vanilla JavaScript with no build step: validates required fields inline
   and composes a pre-filled mailto: draft addressed to the maintainer without
   sending form data to any third-party service. */
(function () {
  var form = document.getElementById("licensing-inquiry-form");
  if (!form) return;

  var es = document.documentElement.lang === "es";
  var contact = form.dataset.contact || "alandanielsalas@gmail.com";
  var confirmBox = document.getElementById("inquiry-confirmation");
  var mailtoLink = document.getElementById("inquiry-mailto-link");
  var draftPreview = document.getElementById("inquiry-draft-preview");
  var copyDraftBtn = document.getElementById("copy-inquiry-draft");
  var copyEmailBtn = document.getElementById("copy-inquiry-email");
  var emailDisplay = document.getElementById("inquiry-email-display");

  var copy = es
    ? {
        emailRequired: "Ingresa tu correo corporativo.",
        emailInvalid: "Ingresa una dirección de correo válida.",
        nameRequired: "Ingresa tu nombre completo.",
        companyRequired: "Ingresa el nombre de tu empresa.",
        selectRequired: "Selecciona una opción.",
        mailSubject: "Solicitud de licencia comercial de CARDIS",
        toLabel: "Para",
        subjectLabel: "Asunto",
        copyDraftLabel: "Copiar borrador",
        copyEmailLabel: "Copiar correo",
        copied: "Copiado",
        selected: "Seleccionado",
        copyFailed: "No se pudo copiar",
        draftCopied: "Borrador de solicitud copiado al portapapeles.",
        emailCopied: "Dirección de correo copiada al portapapeles.",
        draftFallback: "Portapapeles no disponible. Borrador seleccionado: presiona Ctrl+C o Cmd+C para copiar.",
        emailFallback: "Portapapeles no disponible. Copia manualmente la dirección " + contact + ".",
        draftReady: "Borrador de correo listo.",
        errorSummary: function (count, firstMsg) {
          return (
            (count === 1
              ? "1 error en el formulario. "
              : count + " errores en el formulario. ") + firstMsg
          );
        },
      }
    : {
        emailRequired: "Enter your business email.",
        emailInvalid: "Enter a valid email address.",
        nameRequired: "Enter your full name.",
        companyRequired: "Enter your company name.",
        selectRequired: "Select an option.",
        mailSubject: "CARDIS Commercial Licensing Inquiry",
        toLabel: "To",
        subjectLabel: "Subject",
        copyDraftLabel: "Copy inquiry draft",
        copyEmailLabel: "Copy email address",
        copied: "Copied",
        selected: "Selected",
        copyFailed: "Copy failed",
        draftCopied: "Inquiry draft copied to clipboard.",
        emailCopied: "Email address copied to clipboard.",
        draftFallback: "Clipboard unavailable. Inquiry draft selected — press Ctrl+C or Cmd+C to copy.",
        emailFallback: "Clipboard unavailable. Copy " + contact + " manually.",
        draftReady: "Email draft ready.",
        errorSummary: function (count, firstMsg) {
          return (
            (count === 1
              ? "1 form error. "
              : count + " form errors. ") + firstMsg
          );
        },
      };

  function announce(msg, opts) {
    if (window.CARDIS && typeof window.CARDIS.announceStatus === "function") {
      window.CARDIS.announceStatus(msg, opts);
    }
  }

  var emailRe = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

  var fields = [
    {
      el: form.elements["business_email"],
      err: document.getElementById("err-business-email"),
      validate: function (v) {
        if (!v) return copy.emailRequired;
        if (!emailRe.test(v)) return copy.emailInvalid;
        return "";
      },
    },
    {
      el: form.elements["full_name"],
      err: document.getElementById("err-full-name"),
      validate: function (v) {
        return v ? "" : copy.nameRequired;
      },
    },
    {
      el: form.elements["company_name"],
      err: document.getElementById("err-company-name"),
      validate: function (v) {
        return v ? "" : copy.companyRequired;
      },
    },
    {
      el: form.elements["team_size"],
      err: document.getElementById("err-team-size"),
      validate: function (v) {
        return v ? "" : copy.selectRequired;
      },
    },
    {
      el: form.elements["deployment_model"],
      err: document.getElementById("err-deployment-model"),
      validate: function (v) {
        return v ? "" : copy.selectRequired;
      },
    },
    {
      el: form.elements["target_runtime"],
      err: document.getElementById("err-target-runtime"),
      validate: function (v) {
        return v ? "" : copy.selectRequired;
      },
    },
  ];

  function setError(f, msg) {
    if (!f.el) return;
    if (msg) {
      f.el.setAttribute("aria-invalid", "true");
    } else {
      f.el.removeAttribute("aria-invalid");
    }
    if (f.err) f.err.textContent = msg;
  }

  function validateAll() {
    var firstInvalid = null;
    var firstMessage = "";
    var errorCount = 0;
    for (var i = 0; i < fields.length; i++) {
      var f = fields[i];
      if (!f.el) continue;
      var msg = f.validate((f.el.value || "").trim());
      setError(f, msg);
      if (msg) {
        errorCount += 1;
        if (!firstInvalid) {
          firstInvalid = f.el;
          firstMessage = msg;
        }
      }
    }
    return { firstInvalid: firstInvalid, count: errorCount, firstMessage: firstMessage };
  }

  fields.forEach(function (f) {
    if (!f.el) return;
    var evt = f.el.tagName === "SELECT" ? "change" : "input";
    f.el.addEventListener(evt, function () {
      if (f.el.getAttribute("aria-invalid") === "true") {
        setError(f, f.validate((f.el.value || "").trim()));
      }
    });
  });

  var currentDraft = "";

  function flashButton(btn, originalLabel, tempLabel) {
    if (!btn) return;
    btn.textContent = tempLabel;
    if (btn._copyTimer) clearTimeout(btn._copyTimer);
    btn._copyTimer = setTimeout(function () {
      btn._copyTimer = 0;
      btn.textContent = originalLabel;
    }, 1800);
  }

  function selectElementText(el) {
    if (!el || typeof document.createRange !== "function" || typeof window.getSelection !== "function") {
      return false;
    }
    try {
      var range = document.createRange();
      range.selectNodeContents(el);
      var sel = window.getSelection();
      if (!sel) return false;
      sel.removeAllRanges();
      sel.addRange(range);
      if (typeof el.focus === "function") el.focus();
      return true;
    } catch (e) {
      return false;
    }
  }

  function copyWithFallback(text, btn, originalLabel, successMsg, fallbackEl, fallbackBtnLabel, fallbackMsg) {
    var onSuccess = function () {
      flashButton(btn, originalLabel, copy.copied);
      announce(successMsg);
    };
    var onFailure = function () {
      if (fallbackEl) selectElementText(fallbackEl);
      flashButton(btn, originalLabel, fallbackBtnLabel);
      announce(fallbackMsg);
    };
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      try {
        var res = navigator.clipboard.writeText(text);
        if (res && typeof res.then === "function") {
          res.then(onSuccess, onFailure);
        } else {
          onSuccess();
        }
      } catch (e) {
        onFailure();
      }
    } else {
      onFailure();
    }
  }

  function buildInquiry(payload) {
    var subject = copy.mailSubject + " — " + payload.company_name;
    var lines = [
      "Business email: " + payload.business_email,
      "Full name: " + payload.full_name,
      "Company: " + payload.company_name,
      "Team size: " + payload.team_size,
      "Deployment model: " + payload.deployment_model,
      "Target runtime: " + payload.target_runtime,
    ];
    if (payload.project_details) {
      lines.push("", "Project details:", payload.project_details);
    }
    var body = lines.join("\n");
    var draft = copy.toLabel + ": " + contact + "\n" + copy.subjectLabel + ": " + subject + "\n\n" + body;
    var mailtoUrl =
      "mailto:" +
      contact +
      "?subject=" +
      encodeURIComponent(subject) +
      "&body=" +
      encodeURIComponent(body);
    return {
      to: contact,
      subject: subject,
      body: body,
      draft: draft,
      mailtoUrl: mailtoUrl,
    };
  }

  if (copyDraftBtn) {
    copyDraftBtn.addEventListener("click", function () {
      var text = currentDraft || (draftPreview ? draftPreview.textContent : "");
      if (!text) return;
      copyWithFallback(
        text,
        copyDraftBtn,
        copy.copyDraftLabel,
        copy.draftCopied,
        draftPreview,
        copy.selected,
        copy.draftFallback
      );
    });
  }

  if (copyEmailBtn) {
    copyEmailBtn.addEventListener("click", function () {
      copyWithFallback(
        contact,
        copyEmailBtn,
        copy.copyEmailLabel,
        copy.emailCopied,
        emailDisplay,
        copy.copyFailed,
        copy.emailFallback
      );
    });
  }

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    if (confirmBox) confirmBox.hidden = true;

    var validation = validateAll();
    if (validation.firstInvalid) {
      announce(copy.errorSummary(validation.count, validation.firstMessage), { assertive: true });
      validation.firstInvalid.focus();
      return;
    }

    var payload = {
      business_email: form.elements["business_email"].value.trim(),
      full_name: form.elements["full_name"].value.trim(),
      company_name: form.elements["company_name"].value.trim(),
      team_size: form.elements["team_size"].value,
      deployment_model: form.elements["deployment_model"].value,
      target_runtime: form.elements["target_runtime"].value,
      project_details: (form.elements["project_details"] ? form.elements["project_details"].value : "").trim(),
    };

    var inquiry = buildInquiry(payload);
    currentDraft = inquiry.draft;
    if (draftPreview) draftPreview.textContent = inquiry.draft;
    if (mailtoLink) mailtoLink.href = inquiry.mailtoUrl;
    if (copyDraftBtn) copyDraftBtn.disabled = false;
    if (copyEmailBtn) copyEmailBtn.disabled = false;
    if (confirmBox) {
      confirmBox.hidden = false;
      confirmBox.focus();
    }
    announce(copy.draftReady);
    window.location.href = inquiry.mailtoUrl;
  });
})();
