// Test-only tripwire: local fixture sockets only, never a production destination.
const net = require('node:net');
const dns = require('node:dns');
const allowed = host => ['127.0.0.1', '::1', 'localhost'].includes(host);
const denied = () => { throw new Error('CI forbids external network access'); };
const connect = net.Socket.prototype.connect;
net.Socket.prototype.connect = function (...args) {
  // Node internals may pass a normalized [options, callback] tuple.
  const first = Array.isArray(args[0]) ? args[0][0] : args[0];
  const options = typeof first === 'object' ? first : {host: typeof args[1] === 'string' ? args[1] : 'localhost', port: first};
  if (!options || options.path || !allowed(options.host || 'localhost')) denied();
  return connect.apply(this, args);
};
const lookup = dns.lookup;
dns.lookup = function(host, ...args) {
  if (!allowed(host)) denied();
  return lookup.call(this, host, ...args);
};
