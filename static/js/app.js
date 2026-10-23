// Copy buttons: <button data-copy="element-id"> copies that element's text.
(function () {
  "use strict";

  function showResult(button, text) {
    const original = button.dataset.label || button.textContent;
    button.dataset.label = original;
    button.textContent = text;
    window.setTimeout(function () {
      button.textContent = original;
    }, 2000);
  }

  // Fallback when the Clipboard API is unavailable (e.g. plain http on a
  // non-localhost address): select the text so the user can press Ctrl+C.
  function selectText(element) {
    const range = document.createRange();
    range.selectNodeContents(element);
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
  }

  document.addEventListener("click", function (event) {
    const button = event.target.closest("[data-copy]");
    if (!button) {
      return;
    }
    const target = document.getElementById(button.dataset.copy);
    if (!target) {
      return;
    }
    const text = target.textContent;
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(text).then(
        function () {
          showResult(button, "Copied");
        },
        function () {
          selectText(target);
          showResult(button, "Press Ctrl+C");
        }
      );
    } else {
      selectText(target);
      showResult(button, "Press Ctrl+C");
    }
  });
})();
