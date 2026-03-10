#!/usr/bin/env python3
"""
Mock Nautobot API Server for testing nbot_config_context vars plugin.
Returns sample config context data.
"""

from http.server import HTTPServer, BaseHTTPRequestHandler
import json

# Sample config context data matching Nautobot API structure
# Tags include: environment (prod/dev) AND config_context_name (radius/ntp/dns)
MOCK_CONFIG_CONTEXTS = {
    "count": 3,
    "next": None,
    "previous": None,
    "results": [
        {
            "id": "aaaaaaaa-1111-1111-1111-111111111111",
            "name": "radius-prod",
            "weight": 100,
            "description": "RADIUS server configuration for production",
            "is_active": True,
            "tags": [{"name": "prod"}, {"name": "radius"}],
            "data": {
                "radius_servers": [
                    {"host": "radius1.example.com", "port": 1812, "secret": "secret123"},
                    {"host": "radius2.example.com", "port": 1812, "secret": "secret456"}
                ],
                "radius_timeout": 5,
                "radius_retries": 3
            }
        },
        {
            "id": "bbbbbbbb-2222-2222-2222-222222222222",
            "name": "ntp-prod",
            "weight": 200,
            "description": "NTP server configuration for production",
            "is_active": True,
            "tags": [{"name": "prod"}, {"name": "ntp"}],
            "data": {
                "ntp_servers": [
                    "ntp1.example.com",
                    "ntp2.example.com",
                    "ntp3.example.com"
                ],
                "ntp_timezone": "UTC"
            }
        },
        {
            "id": "cccccccc-3333-3333-3333-333333333333",
            "name": "dns-dev",
            "weight": 150,
            "description": "DNS configuration for dev",
            "is_active": True,
            "tags": [{"name": "dev"}, {"name": "dns"}],
            "data": {
                "dns_servers": ["8.8.8.8", "8.8.4.4"],
                "dns_search_domains": ["example.com", "internal.example.com"]
            }
        }
    ]
}


class MockNautobotHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        print(f"[MockNautobot] {args[0]}")

    def do_GET(self):
        # Check authorization header
        auth_header = self.headers.get('Authorization', '')
        if not auth_header.startswith('Token '):
            self.send_response(401)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({"detail": "Authentication credentials were not provided."}).encode())
            return

        # Handle config-contexts endpoint
        if '/api/extras/config-contexts/' in self.path:
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps(MOCK_CONFIG_CONTEXTS).encode())
            print(f"[MockNautobot] Returned {len(MOCK_CONFIG_CONTEXTS['results'])} config contexts")
        else:
            self.send_response(404)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({"detail": "Not found."}).encode())


def run_server(port=8888):
    server_address = ('127.0.0.1', port)
    httpd = HTTPServer(server_address, MockNautobotHandler)
    print(f"[MockNautobot] Starting mock Nautobot server on http://127.0.0.1:{port}")
    print(f"[MockNautobot] Config contexts available: radius, ntp, dns")
    print(f"[MockNautobot] Press Ctrl+C to stop")
    httpd.serve_forever()


if __name__ == '__main__':
    run_server()
