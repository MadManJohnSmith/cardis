/* Commercial licensing inquiry form handler for licensing.html and es/licensing.html.
   Plain vanilla JavaScript with no build step: validates required fields inline,
   blocks spam with a honeypot field, submits to a static-compatible form endpoint,
   and shows a clear fallback contact alias with a pre-filled mailto link if the
   endpoint is unreachable. */
(function () {
  var form = document.getElementById("licensing-inquiry-form");
  if (!form) return;

  var es = document.documentElement.lang === "es";
  var contact = form.dataset.contact || "licensing@cardis.dev";
  var endpoint = (form.dataset.endpoint || "").trim();
  var submitBtn = form.querySelector('button[type="submit"]');
  var confirmBox = document.getElementById("inquiry-confirmation");
  var fallbackBox = document.getElementById("inquiry-fallback");
  var fallbackMailto = document.getElementById("inquiry-fallback-mailto");
  var honeypot = form.querySelector('input[name="_gotcha"]');

  var copy = es
    ? {
        emailRequired: "Ingresa tu correo corporativo.",
        emailInvalid: "Ingresa una dirección de correo válida.",
        nameRequired: "Ingresa tu nombre completo.",
        companyRequired: "Ingresa el nombre de tu empresa.",
        selectRequired: "Selecciona una opción.",
        sending: "Enviando solicitud…",
        submit: "Enviar solicitud de licencia",
        mailSubject: "Solicitud de licencia comercial de CARDIS",
      }
    : {
        emailRequired: "Enter your business email.",
        emailInvalid: "Enter a valid email address.",
        nameRequired: "Enter your full name.",
        companyRequired: "Enter your company name.",
        selectRequired: "Select an option.",
        sending: "Sending inquiry…",
        submit: "Submit licensing inquiry",
        mailSubject: "CARDIS Commercial Licensing Inquiry",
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

  function validateAll() {
    var firstInvalid = null;
    for (var i = 0; i < fields.length; i++) {
      var f = fields[i];
      if (!f.el) continue;
      var msg = f.validate((f.el.value || "").trim());
      setError(f, msg);
      if (msg && !firstInvalid) firstInvalid = f.el;
    }
    return firstInvalid;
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
      encodeURIComponent(contact) +
      "?subject=" +
      encodeURIComponent(copy.mailSubject + " — " + payload.company_name) +
      "&body=" +
      encodeURIComponent(lines.join("\n"))
    );
  }

  function showConfirm() {
    if (fallbackBox) fallbackBox.hidden = true;
    if (confirmBox) {
      confirmBox.hidden = false;
      confirmBox.focus();
    }
  }

  function showFallback(payload) {
    if (confirmBox) confirmBox.hidden = true;
    if (fallbackMailto) fallbackMailto.href = buildMailto(payload);
    if (fallbackBox) {
      fallbackBox.hidden = false;
      fallbackBox.focus();
    }
  }

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    if (confirmBox) confirmBox.hidden = true;
    if (fallbackBox) fallbackBox.hidden = true;

    // Honeypot anti-spam trap: silently drop automated bot submissions.
    if (honeypot && honeypot.value.trim() !== "") {
      form.reset();
      showConfirm();
      return;
    }

    var firstInvalid = validateAll();
    if (firstInvalid) {
      firstInvalid.focus();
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
      language: document.documentElement.lang || "en",
      _subject: copy.mailSubject + " — " + form.elements["company_name"].value.trim(),
    };

    if (!endpoint) {
      form.reset();
      showConfirm();
      return;
    }

    if (submitBtn) {
      submitBtn.disabled = true;
      submitBtn.textContent = copy.sending;
    }

    fetch(endpoint, {
      method: "POST",
      headers: {
        Accept: "application/json",
        "Content-Type": "application/json",
      },
      body: JSON.stringify(payload),
    })
      .then(function (res) {
        if (!res.ok) throw new Error("HTTP " + res.status);
        form.reset();
        showConfirm();
      })
      .catch(function () {
        showFallback(payload);
      })
      .finally(function () {
        if (submitBtn) {
          submitBtn.disabled = false;
          submitBtn.textContent = copy.submit;
        }
      });
  });
})();
