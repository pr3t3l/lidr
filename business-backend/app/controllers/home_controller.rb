class HomeController < ApplicationController
  def show
    render html: <<~HTML.html_safe
      <!doctype html>
      <html lang="es">
        <head>
          <meta charset="utf-8">
          <meta name="viewport" content="width=device-width, initial-scale=1">
          <title>Estimador CAG</title>
          <style>
            body { font: 16px system-ui, sans-serif; max-width: 760px; margin: 3rem auto; padding: 0 1rem; }
            textarea { box-sizing: border-box; min-height: 10rem; padding: .75rem; width: 100%; }
            button { margin-top: 1rem; padding: .65rem 1rem; }
            pre { background: #f4f4f4; overflow: auto; padding: 1rem; white-space: pre-wrap; }
          </style>
        </head>
        <body>
          <h1>Estimador de proyectos</h1>
          <p>Describe el proyecto. Rails enviará la solicitud al servicio IA interno.</p>
          <form id="estimate-form">
            <textarea id="transcript" required>Build an authentication API with PostgreSQL and an admin UI</textarea>
            <button type="submit">Crear estimación</button>
          </form>
          <pre id="result">Esperando una solicitud.</pre>
          <script>
            document.querySelector('#estimate-form').addEventListener('submit', async (event) => {
              event.preventDefault();
              const result = document.querySelector('#result');
              result.textContent = 'Calculando…';
              try {
                const response = await fetch('/estimations', {
                  method: 'POST',
                  headers: { 'Content-Type': 'application/json' },
                  body: JSON.stringify({ transcript: document.querySelector('#transcript').value })
                });
                const body = await response.json();
                result.textContent = JSON.stringify(body, null, 2);
              } catch (error) {
                result.textContent = `Error: ${error.message}`;
              }
            });
          </script>
        </body>
      </html>
    HTML
  end
end
