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
  var draftPreview = document.getElementById("inquiry-draft-preview");
  var copyDraftBtn = document.getElementById("inquiry-copy-draft");
  var copyEmailBtn = document.getElementById("inquiry-copy-email");
  var copyFeedback = document.getElementById("inquiry-copy-feedback");
  var mailtoLink = document.getElementById("inquiry-mailto-link");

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
        labels: {
          businessEmail: "Correo corporativo",
          fullName: "Nombre completo",
          company: "Empresa",
          teamSize: "Tamaño del equipo",
          deploymentModel: "Modelo de despliegue",
          targetRuntime: "Entorno objetivo",
          projectDetails: "Detalles del proyecto",
        },
        copiedBtn: "¡Copiado!",
        copyDraftDone: "Solicitud copiada al portapapeles.",
        copyEmailDone: "Correo copiado: " + contact,
        copyFailed: "No se pudo copiar automáticamente. Selecciona y copia el texto del borrador.",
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
        labels: {
          businessEmail: "Business email",
          fullName: "Full name",
          company: "Company",
          teamSize: "Team size",
          deploymentModel: "Deployment model",
          targetRuntime: "Target runtime",
          projectDetails: "Project details",
        },
        copiedBtn: "Copied!",
        copyDraftDone: "Inquiry copied to clipboard.",
        copyEmailDone: "Email address copied: " + contact,
        copyFailed: "Could not copy automatically. Select and copy the draft text above.",
        draftReady: "Email draft ready.",
        errorSummary: function (count, firstMsg) {
          return (
            (count === 1
              ? "1 form error. "
              : count + " form errors. ") + firstMsg
          );
        },
      };

  var currentDraftText = "";
  var copyDraftLabel = copyDraftBtn ? copyDraftBtn.textContent : "";
  var copyEmailLabel = copyEmailBtn ? copyEmailBtn.textContent : "";
  var buttonTimers = { draft: 0, email: 0 };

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

  function readSelectValue(el) {
    if (!el) return "";
    if (es && el.options && el.selectedIndex >= 0) {
      return (el.options[el.selectedIndex].textContent || el.value || "").trim();
    }
    return (el.value || "").trim();
  }

  function buildDraft(payload) {
    var labels = copy.labels;
    var lines = [
      labels.businessEmail + ": " + payload.business_email,
      labels.fullName + ": " + payload.full_name,
      labels.company + ": " + payload.company_name,
      labels.teamSize + ": " + payload.team_size,
      labels.deploymentModel + ": " + payload.deployment_model,
      labels.targetRuntime + ": " + payload.target_runtime,
    ];
    if (payload.project_details) {
      lines.push("", labels.projectDetails + ":", payload.project_details);
    }
    var subject = copy.mailSubject + " — " + payload.company_name;
    var body = lines.join("\n");
    var previewLines = [
      copy.toLabel + ": " + contact,
      copy.subjectLabel + ": " + subject,
      "",
      body,
    ];
    return {
      subject: subject,
      body: body,
      previewText: previewLines.join("\n"),
      mailtoUrl:
        "mailto:" +
        contact +
        "?subject=" +
        encodeURIComponent(subject) +
        "&body=" +
        encodeURIComponent(body),
    };
  }

  function fallbackCopy(text) {
    var active = document.activeElement;
    var ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.top = "-9999px";
    ta.style.left = "-9999px";
    document.body.appendChild(ta);
    ta.focus();
    ta.select();
    var ok = false;
    try {
      ok = document.execCommand("copy");
    } catch (e) {
      ok = false;
    }
    document.body.removeChild(ta);
    if (active && typeof active.focus === "function") {
      active.focus();
    }
    return ok;
  }

  function copyToClipboard(text) {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      return navigator.clipboard.writeText(text).then(
        function () {
          return true;
        },
        function () {
          return fallbackCopy(text);
        }
      );
    }
    return Promise.resolve(fallbackCopy(text));
  }

  function setCopyFeedback(message, isError) {
    if (!copyFeedback) return;
    copyFeedback.classList.toggle("is-error", !!isError);
    copyFeedback.textContent = "";
    if (!message) return;
    if (typeof requestAnimationFrame === "function") {
      requestAnimationFrame(function () {
        copyFeedback.textContent = message;
      });
    } else {
      copyFeedback.textContent = message;
    }
  }

  function flashButton(btn, key, originalLabel) {
    if (!btn) return;
    if (buttonTimers[key]) clearTimeout(buttonTimers[key]);
    btn.textContent = copy.copiedBtn;
    buttonTimers[key] = setTimeout(function () {
      buttonTimers[key] = 0;
      btn.textContent = originalLabel;
    }, 1800);
  }

  function resetCopyState() {
    if (buttonTimers.draft) {
      clearTimeout(buttonTimers.draft);
      buttonTimers.draft = 0;
    }
    if (buttonTimers.email) {
      clearTimeout(buttonTimers.email);
      buttonTimers.email = 0;
    }
    if (copyDraftBtn && copyDraftLabel) copyDraftBtn.textContent = copyDraftLabel;
    if (copyEmailBtn && copyEmailLabel) copyEmailBtn.textContent = copyEmailLabel;
    setCopyFeedback("", false);
  }

  if (copyDraftBtn) {
    copyDraftBtn.addEventListener("click", function () {
      var text = currentDraftText || (draftPreview ? draftPreview.textContent.trim() : "");
      if (!text) return;
      copyToClipboard(text).then(function (ok) {
        if (ok) {
          flashButton(copyDraftBtn, "draft", copyDraftLabel);
          setCopyFeedback(copy.copyDraftDone, false);
        } else {
          setCopyFeedback(copy.copyFailed, true);
        }
      });
    });
  }

  if (copyEmailBtn) {
    copyEmailBtn.addEventListener("click", function () {
      copyToClipboard(contact).then(function (ok) {
        if (ok) {
          flashButton(copyEmailBtn, "email", copyEmailLabel);
          setCopyFeedback(copy.copyEmailDone, false);
        } else {
          setCopyFeedback(copy.copyFailed, true);
        }
      });
    });
  }

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    if (confirmBox) confirmBox.hidden = true;
    resetCopyState();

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
      team_size: readSelectValue(form.elements["team_size"]),
      deployment_model: readSelectValue(form.elements["deployment_model"]),
      target_runtime: readSelectValue(form.elements["target_runtime"]),
      project_details: (form.elements["project_details"] ? form.elements["project_details"].value : "").trim(),
    };

    var draft = buildDraft(payload);
    currentDraftText = draft.previewText;
    if (draftPreview) draftPreview.textContent = draft.previewText;
    if (mailtoLink) mailtoLink.href = draft.mailtoUrl;
    if (confirmBox) {
      confirmBox.hidden = false;
      confirmBox.focus();
    }
    announce(copy.draftReady);
    window.location.href = draft.mailtoUrl;
  });
})();
