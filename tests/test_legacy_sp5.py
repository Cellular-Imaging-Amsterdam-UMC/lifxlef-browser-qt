import json
import struct
import xml.etree.ElementTree as ET

import pytest

from leica_browser_qt._convertleica_backend.ParseLeicaImageXML import parse_image_xml
from leica_browser_qt._convertleica_backend.ParseLeicaImageXMLLite import parse_image_xml_lite
from leica_browser_qt._convertleica_backend.ReadLeicaLIF import read_leica_lif


def _write_legacy_lif(path):
    xml = (
        '<LMSDataContainerHeader Version="2">'
        '<Element Name="Experiment"><Memory Size="0" MemoryBlockID="MemBlock_17"/>'
        '<Children><Element Name="Sequence">'
        '<Memory Size="0" MemoryBlockID="MemBlock_30"/><Children>'
        '<Element Name="Job 3_009"><Memory Size="4" MemoryBlockID="MemBlock_32"/></Element>'
        '</Children></Element></Children></Element>'
        '</LMSDataContainerHeader>'
    )
    encoded_xml = xml.encode('utf-16')
    with path.open('wb') as lif:
        lif.write(struct.pack('i', 112))
        lif.write(struct.pack('i', 0))
        lif.write(struct.pack('B', 42))
        lif.write(struct.pack('i', len(encoded_xml) // 2))
        lif.write(encoded_xml)


def _reverse_z_image_xml():
    root = ET.Element('Element', {'Name': 'Job 3_009'})
    image = ET.SubElement(ET.SubElement(root, 'Data'), 'Image')
    description = ET.SubElement(image, 'ImageDescription')
    dimensions = ET.SubElement(description, 'Dimensions')
    for dim_id, count, length, unit in (
        ('1', '1024', '0.00009372629', 'm'),
        ('2', '1024', '0.00009372629', 'm'),
        ('3', '32', '-0.0000091884', 'm'),
        ('4', '16', '900.05', 's'),
    ):
        ET.SubElement(dimensions, 'DimensionDescription', {
            'DimID': dim_id,
            'NumberOfElements': count,
            'Length': length,
            'Unit': unit,
            'BytesInc': '1',
        })
    return root


def _sp5_metadata_xml():
    root = _reverse_z_image_xml()
    image = root.find('./Data/Image')
    hardware = ET.SubElement(image, 'Attachment', {'Name': 'HardwareSettingList'})
    scanner = ET.SubElement(hardware, 'ScannerSetting')
    for identifier, value in {
        'SystemType': 'TCS SP5', 'csScanMode': 'xyzt', 'dblZoom': '2.5',
        'dblPinhole': '0.000156', 'dblPinholeAiry': '1.0',
        'nLineAccumulation': '3', 'nSections': '32',
    }.items():
        ET.SubElement(scanner, 'ScannerSettingRecord', {
            'Identifier': identifier, 'Variant': value, 'Unit': '', 'Description': '',
        })
    filters = ET.SubElement(hardware, 'FilterSetting')
    for object_name, class_name, attribute, value, description in (
        ('Hardware Tree', 'CFolderHardwareTree', 'System_Number', '5100001274', ''),
        ('DM6000', 'CMicroscopeStand', 'TLD_Settings', '100', ''),
        ('DM6000 Turret', 'CTurret', 'Objective', 'HCX APO L U-V-I  63.0x0.90 WATER  UV', ''),
        ('DM6000 Turret', 'CTurret', 'OrderNumber', '11506148', ''),
        ('DM6000 Turret', 'CTurret', 'NumericalAperture', '0.9', ''),
        ('DM6000 Turret', 'CTurret', 'RefractionIndex', '1.33', ''),
        ('Visible AOTF-7', 'CAotf', 'Intensity', '15', 'AOTF (514)'),
        ('Laser (Argon, visible)', 'CLaser', 'Wavelength', '458', ''),
        ('Laser (Argon, visible)', 'CLaser', 'Power State', 'On', ''),
        ('HyD 1', 'CDetectionUnit', 'State', 'Active', ''),
        ('HyD 1', 'CDetectionUnit', 'HighVoltage', '10', ''),
        ('HyD 1', 'CDetectionUnit', 'AcquisitionMode', 'PhotonCounting', ''),
        ('Scan Head', 'CScanCtrlUnit', 'Speed', '8000', ''),
        ('Reson. Galvo Pan', 'CFilterWheel', 'Filter', 'Center', ''),
        ('SP Mirror Channel 1', 'CSpectrophotometerUnit', 'Wavelength', '524', ''),
        ('SP Mirror Channel 1', 'CSpectrophotometerUnit', 'Wavelength', '649.441552', ''),
    ):
        ET.SubElement(filters, 'FilterSettingRecord', {
            'ObjectName': object_name, 'ClassName': class_name, 'Attribute': attribute,
            'Variant': value, 'Description': description,
        })
    return root


def test_legacy_folder_and_image_use_memory_block_ids(tmp_path):
    path = tmp_path / 'legacy-sp5.lif'
    _write_legacy_lif(path)

    root = json.loads(read_leica_lif(str(path)))
    assert root['children'][0]['uuid'] == 'MemBlock_30'

    folder = json.loads(read_leica_lif(str(path), folder_uuid='MemBlock_30'))
    assert [(child['name'], child['uuid']) for child in folder['children']] == [
        ('Job 3_009', 'MemBlock_32'),
    ]


@pytest.mark.parametrize('parser', [parse_image_xml, parse_image_xml_lite])
def test_reverse_sp5_z_stack_has_positive_micrometer_spacing(parser):
    metadata = parser(_reverse_z_image_xml())

    assert metadata['resunit'] == 'm'
    assert metadata['zres'] == pytest.approx(2.964e-7)
    assert metadata['zres2'] == pytest.approx(0.2964)


def test_legacy_sp5_metadata_is_normalized_and_preserved():
    metadata = parse_image_xml(_sp5_metadata_xml())

    assert metadata['SystemTypeName'] == 'TCS SP5'
    assert metadata['MicroscopeModel'] == 'DM6000'
    assert metadata['mic_type'] == 'IncohConfMicr'
    assert metadata['mic_type2'] == 'confocal'
    assert metadata['system_serial_number'] == '5100001274'
    assert metadata['objective'] == 'HCX APO L U-V-I  63.0x0.90 WATER  UV'
    assert metadata['objective_order_number'] == '11506148'
    assert metadata['magnification'] == 63.0
    assert metadata['na'] == 0.9
    assert metadata['refractiveindex'] == 1.33
    assert metadata['immersion'] == 'Water'
    assert metadata['excitation'] == [514.0]
    assert metadata['emission'] == [587]
    assert metadata['detector_types'] == ['HyD']
    assert metadata['detector_acquisition_modes'] == ['PhotonCounting']
    assert metadata['laser_intensities'] == [
        {'wavelength_nm': 514, 'intensity_percent': 15.0},
    ]
    assert metadata['lasers'][0]['wavelength_nm'] == 458.0
    assert metadata['lasers'][0]['power_state'] == 'On'
    assert 'SystemType' in metadata['legacy_scanner_settings']
    assert len(metadata['legacy_hardware_settings']) == 16
