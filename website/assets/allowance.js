(() => {
  const panel = document.querySelector(".allowance");
  if (!panel) return;
  const next = panel.querySelector("#advance");
  const reset = panel.querySelector("#restart");
  const steps = [
    [2, "Each summary costs one credit. A comparison costs one more.", "Summarize proposal A"],
    [1, "Proposal A prioritizes raised beds. The agent keeps one credit in change.", "Summarize proposal B"],
    [0, "Proposal B prioritizes fruit trees. Both summaries are saved. The comparison needs one more credit.", "Add one credit"],
    [1, "The allowance is ready. The agent can reuse both summaries.", "Buy the comparison"],
    [0, "Finished. Raised beds offer a faster first harvest. Fruit trees need more time to mature.", "Try again"]
  ];
  let index = 0;
  function render() {
    const [count, message, label] = steps[index];
    panel.querySelector("#balance").textContent = count + (count === 1 ? " credit left" : " credits left");
    panel.querySelector("#progress").textContent = message;
    next.textContent = label;
    next.hidden = false;
    const save = panel.querySelector("#save-sample");
    if (save) save.hidden = index !== steps.length - 1;
    reset.hidden = index === 0 || index === steps.length - 1;
  }
  next.addEventListener("click", () => {
    index = (index + 1) % steps.length;
    render();
  });
  reset.addEventListener("click", () => {
    index = 0;
    render();
    next.focus();
  });
  render();
})();
