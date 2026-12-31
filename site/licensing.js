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

  var copy = es
    ? {
        emailRequired: "Ingresa tu correo corporativo.",
        emailInvalid: "Ingresa una dirección de correo válida.",
        nameRequired: "Ingresa tu nombre completo.",
        companyRequired: "Ingresa el nombre de tu empresa.",
        selectRequired: "Selecciona una opción.",
        mailSubject: "Solicitud de licencia comercial de CARDIS",
        errorSummaryOne: "Corrige 1 campo obligatorio: ",
        errorSummaryMany: "Corrige {count} campos obligatorios. ",
        confirmReady: "Borrador de correo listo. Tu cliente de correo debería abrirse con la solicitud prellenada.",
      }
    : {
        emailRequired: "Enter your business email.",
        emailInvalid: "Enter a valid email address.",
        nameRequired: "Enter your full name.",
        companyRequired: "Enter your company name.",
        selectRequired: "Select an option.",
        mailSubject: "CARDIS Commercial Licensing Inquiry",
        errorSummaryOne: "Please fix 1 required field: ",
        errorSummaryMany: "Please fix {count} required fields. ",
        confirmReady: "Email draft ready. Your email client should open with a pre-filled inquiry.",
      };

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

  function announce(message, options) {
    if (window.CARDIS && typeof window.CARDIS.announceStatus === "function") {
      window.CARDIS.announceStatus(message, options);
    }
  }

  function validateAll() {
    var firstInvalid = null;
    var firstMsg = "";
    var invalidCount = 0;
    for (var i = 0; i < fields.length; i++) {
      var f = fields[i];
      if (!f.el) continue;
      var msg = f.validate((f.el.value || "").trim());
      setError(f, msg);
      if (msg) {
        invalidCount++;
        if (!firstInvalid) {
          firstInvalid = f.el;
          firstMsg = msg;
        }
      }
    }
    return {
      firstInvalid: firstInvalid,
      firstMsg: firstMsg,
      invalidCount: invalidCount,
    };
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

  function buildMailto(payload) {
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
    return (
      "mailto:" +
      contact +
      "?subject=" +
      encodeURIComponent(copy.mailSubject + " — " + payload.company_name) +
      "&body=" +
      encodeURIComponent(lines.join("\n"))
    );
  }

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    if (confirmBox) confirmBox.hidden = true;

    var validation = validateAll();
    if (validation.firstInvalid) {
      var summary =
        validation.invalidCount === 1
          ? copy.errorSummaryOne + validation.firstMsg
          : copy.errorSummaryMany.replace("{count}", String(validation.invalidCount)) + validation.firstMsg;
      announce(summary, { assertive: true });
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

    var mailtoUrl = buildMailto(payload);
    if (mailtoLink) mailtoLink.href = mailtoUrl;
    if (confirmBox) {
      confirmBox.hidden = false;
      confirmBox.focus();
    }
    announce(copy.confirmReady);
    window.location.href = mailtoUrl;
  });
})();
