"""Extract the reviewed booking requests and their referenced OpenAPI schemas."""

def booking_schema(spec):
    operations = {}
    definitions = {}
    schemas = spec['components']['schemas']

    def collect(node):
        if isinstance(node, list):
            for child in node:
                collect(child)
        if isinstance(node, dict):
            if '$ref' in node:
                name = node['$ref'].split('/')[-1]
                if name not in definitions:
                    definitions[name] = schemas[name]
                    collect(definitions[name])
            for child in node.values():
                collect(child)

    for path in ['/api/booking-drafts', '/api/pricing/quote', '/api/availability/holds', '/api/bookings']:
        op = spec['paths'][path]['post']
        request = op['requestBody']
        collect(request)
        operations['POST ' + path] = {'body': request, 'parameters': op.get('parameters', [])}
        collect(operations['POST ' + path]['parameters'])
    return {'operations': operations, 'schemas': definitions}
