document.addEventListener("DOMContentLoaded", () => {
    const trackBoxes = document.querySelectorAll(".delivery-track-box");
    const liveTracker = document.getElementById("live-tracker");
    const simulateBtn = document.getElementById("simulate-ride-btn");
  
    const statusConfig = {
      "Pending": { percent: 12, message: "Order received!" },
      "Confirmed": { percent: 30, message: "Kitchen confirmed" },
      "Preparing": { percent: 52, message: "Cooking fresh food" },
      "Out for Delivery": { percent: 80, message: "Rider zooming to you!" },
      "Delivered": { percent: 96, message: "Delivered! Enjoy!" },
      "Cancelled": { percent: 0, message: "Order cancelled" }
    };
  
    const orderedStages = ["Pending", "Confirmed", "Preparing", "Out for Delivery", "Delivered"];
  
    function renderRiderPosition(status) {
      const cfg = statusConfig[status] || statusConfig["Pending"];
      trackBoxes.forEach((box) => {
        box.dataset.status = status;
        const rider = box.querySelector("#bike-rider");
        const progress = box.querySelector("#road-progress");
        const bubble = box.querySelector("#rider-bubble");
        const tag = box.querySelector("#bike-rider .rider-tag");
  
        if (rider) {
          rider.style.left = `${cfg.percent}%`;
        }
        if (progress) {
          progress.style.width = `${cfg.percent}%`;
        }
        if (bubble) {
          bubble.textContent = cfg.message;
        }
        if (tag) {
          tag.textContent = status;
        }
      });
  
      const stageEls = document.querySelectorAll("#stage-steps .stage-step");
      const activeIndex = orderedStages.indexOf(status);
  
      stageEls.forEach((stepEl, idx) => {
        stepEl.classList.remove("done", "current");
        if (status === "Delivered" && idx <= activeIndex) {
          stepEl.classList.add("done");
        } else if (activeIndex >= 0 && idx < activeIndex) {
          stepEl.classList.add("done");
        } else if (idx === activeIndex) {
          stepEl.classList.add("current");
        }
      });
    }
  
    // Initial position from server status
    const initialStatus =
      (liveTracker && liveTracker.dataset.status) ||
      (trackBoxes[0] && trackBoxes[0].dataset.status) ||
      "Pending";
    renderRiderPosition(initialStatus);
  
    // If on order_success page, smoothly nudge rider forward slightly as a celebratory preview
    if (!liveTracker && trackBoxes.length > 0 && initialStatus === "Pending") {
      setTimeout(() => {
        renderRiderPosition("Confirmed");
      }, 900);
    }
  
    // Button on track_order page to preview all delivery stages smoothly
    if (simulateBtn) {
      simulateBtn.addEventListener("click", () => {
        const demoSequence = ["Pending", "Confirmed", "Preparing", "Out for Delivery", "Delivered"];
        demoSequence.forEach((st, i) => {
          setTimeout(() => {
            const textEl = document.getElementById("live-status-text");
            const pillEl = document.getElementById("live-status-pill");
            if (textEl) textEl.textContent = st;
            if (pillEl) {
              pillEl.textContent = st;
              pillEl.className = `status-pill status-${st.toLowerCase().replaceAll(" ", "-")}`;
            }
            renderRiderPosition(st);
          }, i * 1100);
        });
      });
    }
  
    // Poll backend status every 6 seconds when viewing a live order
    if (liveTracker && liveTracker.dataset.orderId) {
      const orderId = liveTracker.dataset.orderId;
      setInterval(async () => {
        try {
          const res = await fetch(`/api/orders/${orderId}/status`);
          if (!res.ok) return;
          const data = await res.json();
          if (data.status) {
            const textEl = document.getElementById("live-status-text");
            const pillEl = document.getElementById("live-status-pill");
            if (textEl) textEl.textContent = data.status;
            if (pillEl) {
              pillEl.textContent = data.status;
              pillEl.className = `status-pill status-${data.status.toLowerCase().replaceAll(" ", "-")}`;
            }
            renderRiderPosition(data.status);
          }
        } catch (err) {
          console.error("Status poll error:", err);
        }
      }, 6000);
    }
  });