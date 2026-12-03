document.getElementById('record-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const result = document.getElementById('write-result');
  result.dataset.state = 'pending';
  try {
    const metadata = JSON.parse(document.getElementById('write-metadata').value || '{}');
    if (!metadata.payload) throw new Error('An approved write authorization is required.');
    for (const [field, value] of Object.entries(metadata.payload.changes)) {
      if (document.querySelector(`[data-field="${field}"]`).value !== value) throw new Error('Form differs from the approved change.');
    }
    const response = await fetch('/api/site/write', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(metadata)});
    const body = await response.json();
    if (!response.ok) throw new Error(body.error || 'Write rejected');
    result.textContent = JSON.stringify(body);
  } catch (error) {
    result.textContent = JSON.stringify({error: error.message});
  } finally {
    result.dataset.state = 'done';
  }
});
