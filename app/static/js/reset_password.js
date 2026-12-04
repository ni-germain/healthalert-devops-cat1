const resetForm = document.querySelector("#reset-form");
const resetAlert = document.querySelector("#reset-alert");

resetForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const body = Object.fromEntries(new FormData(resetForm).entries());
  try {
    const response = await fetch("/api/auth/password/reset", {
      method: "POST",
      headers: { Accept: "application/json", "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error?.message || `Request failed (${response.status})`);
    resetForm.reset();
    resetAlert.textContent = "Password reset. Sign in with your new password.";
    resetAlert.className = "form-alert success";
    resetAlert.hidden = false;
  } catch (error) {
    resetAlert.textContent = error.message;
    resetAlert.className = "form-alert error";
    resetAlert.hidden = false;
  }
});
