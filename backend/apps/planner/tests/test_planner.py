from unittest.mock import patch, MagicMock
from django.test import TestCase
from rest_framework.test import APIClient
from rest_framework import status
from apps.integrations.exceptions import IlyncNotFoundException, IlyncTimeoutException, IlyncAuthException
from apps.planner.services.ilync_planner_service import IlyncPlannerService

class PlannerServiceTestCase(TestCase):
    def setUp(self):
        self.plan_id = "43710240-7dd9-4f05-bb87-fc36b85238e5"

    @patch('apps.planner.services.ilync_planner_service.IlyncClient')
    def test_service_get_plan_details(self, MockClient):
        mock_client = MockClient.return_value
        mock_client.get.return_value = {
            "success": True,
            "data": {"id": self.plan_id, "planName": "Test Plan"}
        }
        service = IlyncPlannerService(client=mock_client)
        details = service.get_plan_details(self.plan_id)
        self.assertEqual(details.get('planName'), "Test Plan")

    @patch('apps.planner.services.ilync_planner_service.IlyncClient')
    def test_service_get_map_layers(self, MockClient):
        mock_client = MockClient.return_value
        mock_client.get.return_value = {
            "success": True,
            "data": {
                "paths": {"type": "FeatureCollection", "features": []},
                "nodes": {"type": "FeatureCollection", "features": []}
            }
        }
        service = IlyncPlannerService(client=mock_client)
        layers = service.get_plan_map_layers(self.plan_id)
        self.assertEqual(layers.get('planId'), self.plan_id)
        self.assertIn('paths', layers)
        self.assertIn('nodes', layers)

    @patch('apps.planner.services.ilync_planner_service.IlyncClient')
    def test_service_get_map_layers_timeout(self, MockClient):
        mock_client = MockClient.return_value
        mock_client.get.side_effect = IlyncTimeoutException()
        service = IlyncPlannerService(client=mock_client)
        with self.assertRaises(IlyncTimeoutException):
            service.get_plan_map_layers(self.plan_id)


class PlannerAPITestCase(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.plan_id = "43710240-7dd9-4f05-bb87-fc36b85238e5"

    @patch.object(IlyncPlannerService, 'get_plan_details')
    def test_get_plan_details_endpoint(self, mock_get_details):
        mock_get_details.return_value = {
            "id": self.plan_id,
            "planName": "Jaipur Ring 3 Trenching Plan",
            "circle": "RAJASTHAN",
            "district": "JAIPUR",
            "lengthKm": 12.5,
            "segments": []
        }

        response = self.client.get(f'/api/planner/{self.plan_id}/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()
        self.assertTrue(data.get('success'))
        self.assertEqual(data.get('data', {}).get('planName'), "Jaipur Ring 3 Trenching Plan")

    @patch.object(IlyncPlannerService, 'get_plan_map_layers')
    def test_get_plan_map_layers_endpoint(self, mock_get_layers):
        mock_get_layers.return_value = {
            "planId": self.plan_id,
            "paths": {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "geometry": {
                            "type": "LineString",
                            "coordinates": [[75.7873, 26.9124], [75.8000, 26.9200]]
                        },
                        "properties": {
                            "routeName": "Route A-B",
                            "color": "#06b6d4"
                        }
                    }
                ]
            },
            "nodes": {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "geometry": {
                            "type": "Point",
                            "coordinates": [75.7873, 26.9124]
                        },
                        "properties": {
                            "nodeName": "Node A",
                            "nodeType": "MH"
                        }
                    }
                ]
            }
        }

        response = self.client.get(f'/api/planner/{self.plan_id}/map-layers/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.json()
        self.assertTrue(data.get('success'))
        self.assertIn('paths', data.get('data', {}))
        self.assertIn('nodes', data.get('data', {}))

    @patch.object(IlyncPlannerService, 'get_plan_details')
    def test_get_plan_details_not_found(self, mock_get_details):
        mock_get_details.side_effect = IlyncNotFoundException("Plan not found")
        response = self.client.get(f'/api/planner/non-existent-plan/')
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)


class BoqPlannerTests(TestCase):
    def setUp(self):
        from rest_framework.test import APIClient
        self.client = APIClient()
        self.boq_id = '74530f4f-1a61-45e3-801b-d62c4a9086b0'

    def _build_sample_kmz(self):
        import io
        import zipfile
        kml = """<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2">
  <Document>
    <Style id="LineStyle1"><LineStyle><color>ff1134fa</color></LineStyle></Style>
    <Folder>
      <name>BANDIKUI</name>
      <Folder>
        <name>Block_Router</name>
        <Placemark>
          <name>BANDIKUI</name>
          <description><![CDATA[<table><tr><td>site_type</td><td>OLT</td></tr><tr><td>router_typ</td><td>B</td></tr><tr><td>asset_code</td><td>081090660BN</td></tr></table>]]></description>
          <Point><coordinates>76.571,27.051,0</coordinates></Point>
        </Placemark>
      </Folder>
      <Folder>
        <name>GP_Layer</name>
        <Folder>
          <name>Existing_GP</name>
          <Placemark>
            <name>ABHANERI</name>
            <description><![CDATA[<table><tr><td>site_type</td><td>GRAM_PANCHAYAT_BHAVAN</td></tr><tr><td>loc_name</td><td>ABHANERI</td></tr></table>]]></description>
            <Point><coordinates>76.606,27.007,0</coordinates></Point>
          </Placemark>
        </Folder>
      </Folder>
      <Folder>
        <name>OFC_Layer</name>
        <Folder>
          <name>OFC_Layer_Ring-A01</name>
          <Folder>
            <name>NEW</name>
            <Placemark>
              <name>RAJASTHAN</name>
              <styleUrl>#LineStyle1</styleUrl>
              <description><![CDATA[<table><tr><td>ofc_name</td><td>081090660BN TO ABHANERI</td></tr><tr><td>seg_length</td><td>1850.5</td></tr><tr><td>ring_no</td><td>A01</td></tr><tr><td>fiber_size</td><td>24F</td></tr><tr><td>consmethod</td><td>HDD</td></tr><tr><td>seg_asset</td><td>SEG001</td></tr><tr><td>Type</td><td>NEW</td></tr></table>]]></description>
              <LineString><coordinates>76.571,27.051,0 76.590,27.025,0 76.606,27.007,0</coordinates></LineString>
            </Placemark>
          </Folder>
        </Folder>
      </Folder>
    </Folder>
  </Document>
</kml>"""
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as zf:
            zf.writestr('doc.kml', kml)
        return buf.getvalue()

    @patch.object(IlyncPlannerService, 'get_all_boq_plans')
    def test_boq_plans_list_endpoint(self, mock_list):
        mock_list.return_value = {
            'total': 1,
            'plans': [{'id': self.boq_id, 'planName': 'GOSSAIGAON - KOKRAJHAR - ASSAM - 2635', 'boqType': 'EXTERNAL', 'lengthKm': 88.37}]
        }
        res = self.client.get('/api/planner/boq/plans/')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()['data']['total'], 1)

    def test_parse_boq_kmz_and_map_layers_endpoint(self):
        from apps.planner.services.ilync_planner_service import _parse_boq_kmz_to_layers

        kmz_bytes = self._build_sample_kmz()
        layers = _parse_boq_kmz_to_layers(
            kmz_bytes,
            self.boq_id,
            {'planName': 'BANDIKUI - DAUSA - RAJASTHAN - 660', 'boqType': 'BROWN', 'lengthKm': 1.85},
        )
        self.assertEqual(layers['routeCount'], 1)
        self.assertEqual(layers['nodeCount'], 2)
        self.assertEqual(layers['paths']['features'][0]['properties']['routeName'], '081090660BN TO ABHANERI')
        self.assertEqual(layers['paths']['features'][0]['properties']['ringNo'], 'A01')
        self.assertEqual(layers['paths']['features'][0]['properties']['color'], '#fa3411')
        node_types = {n['properties']['nodeName']: n['properties']['nodeType'] for n in layers['nodes']['features']}
        self.assertEqual(node_types['BANDIKUI'], 'BLOCK_ROUTER')
        self.assertEqual(node_types['ABHANERI'], 'GP')

        with patch.object(IlyncPlannerService, 'get_boq_plan_map_layers', return_value=layers):
            res = self.client.get(f'/api/planner/boq/{self.boq_id}/map-layers/')
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.json()['data']['routeCount'], 1)

