// Asks before a form that cannot be undone. Everything else works without JavaScript.
document.addEventListener("submit", (event) => {
  const question = event.target.dataset.confirm;
  if (question && !window.confirm(question)) event.preventDefault();
});
