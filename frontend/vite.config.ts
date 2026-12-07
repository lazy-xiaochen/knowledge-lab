import { createReadStream, readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { defineConfig, type Plugin } from 'vite'
import react from '@vitejs/plugin-react'

const require = createRequire(import.meta.url)
const documentationFiles = {
  'swagger-ui-bundle.js': 'text/javascript',
  'swagger-ui.css': 'text/css',
  'init.js': 'text/javascript',
}

const swaggerInit = `SwaggerUIBundle({
  url: '/api/openapi.json',
  dom_id: '#swagger-ui',
  validatorUrl: null,
  requestInterceptor: request => {
    if (!['GET', 'HEAD', 'OPTIONS'].includes((request.method || 'GET').toUpperCase())) {
      request.headers['X-KL-Request'] = '1'
    }
    return request
  },
});`

function localSwaggerAssets(): Plugin {
  return {
    name: 'knowledge-lab-swagger',
    configureServer(server) {
      server.middlewares.use('/swagger-assets', (request, response, next) => {
        const name = request.url?.replace(/^\//, '') as keyof typeof documentationFiles
        if (!Object.hasOwn(documentationFiles, name)) return next()
        response.setHeader('Content-Type', documentationFiles[name])
        if (name === 'init.js') response.end(swaggerInit)
        else createReadStream(require.resolve('swagger-ui-dist/' + name)).pipe(response)
      })
    },
    generateBundle() {
      for (const name of Object.keys(documentationFiles)) {
        this.emitFile({
          type: 'asset', fileName: 'swagger-assets/' + name,
          source: name === 'init.js' ? swaggerInit : readFileSync(require.resolve('swagger-ui-dist/' + name)),
        })
      }
    },
  }
}

const proxy = { '/api': process.env.KL_API_PROXY || 'http://127.0.0.1:8000' }
export default defineConfig({
  plugins: [react(), localSwaggerAssets()],
  build: {
    rolldownOptions: {
      output: {
        codeSplitting: {
          groups: [
            { name: 'codemirror', test: /node_modules[/\\](?:@codemirror|@lezer|@uiw)[/\\]/ },
            { name: 'math', test: /node_modules[/\\]katex[/\\]/ },
          ],
        },
      },
    },
  },
  server: { host: '127.0.0.1', strictPort: true, proxy },
  preview: { host: '127.0.0.1', strictPort: true, proxy },
})
