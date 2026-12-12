document.addEventListener("DOMContentLoaded", () => {
    // Auto-dismiss flash alerts gently after 5 seconds
    const flashes = document.querySelectorAll(".flash");
    flashes.forEach((el) => {
      setTimeout(() => {
        el.style.transition = "opacity 0.4s ease, transform 0.4s ease";
        el.style.opacity = "0";
        el.style.transform = "translateY(-6px)";
        setTimeout(() => el.remove(), 420);
      }, 5000);
    });
  });