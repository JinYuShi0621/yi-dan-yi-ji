const quantityInputs = Array.from(document.querySelectorAll('[data-price]'));
const total = document.querySelector('[data-total]');
if (total) {
  function updateTotal() {
    const cents = quantityInputs.reduce((sum, input) => {
      const quantity = Number(input.value);
      return sum + (Number.isInteger(quantity) && quantity > 0 ? quantity * Number(input.dataset.price) : 0);
    }, 0);
    total.value = '¥' + (cents / 100).toFixed(2);
  }
  quantityInputs.forEach(input => input.addEventListener('input', updateTotal));
  updateTotal();
}
document.querySelectorAll('[data-confirm]').forEach(button => {
  button.addEventListener('click', event => {
    if (!window.confirm(button.dataset.confirm)) event.preventDefault();
  });
});
