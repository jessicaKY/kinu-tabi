// One stable local entry; the frontend and API run at the canonical origin.
import http from 'node:http';
import { fileURLToPath } from 'node:url';

export const PRIMARY = 'https://www.jessicakylin.com';
export function createServer() {
  return http.createServer((request, response) => {
    const path = request.url?.startsWith('/') ? request.url : '/';
    response.writeHead(307, {
      Location: PRIMARY + path,
      'Cache-Control': 'no-store',
      'X-Kinu-Frontend-Mode': 'shared-canonical',
      'X-Content-Type-Options': 'nosniff',
    });
    response.end();
  });
}
if (process.argv[1] === fileURLToPath(import.meta.url)) {
  createServer().listen(5173, '127.0.0.1', () => {
    console.log('5173 -> ' + PRIMARY + ' (shared frontend, no local build)');
  });
}
