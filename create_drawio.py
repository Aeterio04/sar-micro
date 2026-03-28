import xml.etree.ElementTree as ET
from xml.dom import minidom

# Create draw.io XML
mxfile = ET.Element('mxfile', {'host': 'app.diagrams.net'})
diagram = ET.SubElement(mxfile, 'diagram', {'id': 'sar', 'name': 'SAR Pipeline'})
model = ET.SubElement(diagram, 'mxGraphModel', {
    'dx': '1434', 'dy': '790', 'grid': '1', 'page': '0',
    'background': 'none', 'defaultFontFamily': 'Helvetica'
})
root = ET.SubElement(model, 'root')
ET.SubElement(root, 'mxCell', {'id': '0'})
ET.SubElement(root, 'mxCell', {'id': '1', 'parent': '0'})

# Helper
def box(id, val, x, y, w, h, fill='#dae8fc', stroke='#6c8ebf'):
    c = ET.SubElement(root, 'mxCell', {
        'id': id, 'value': val, 'vertex': '1', 'parent': '1',
        'style': f'rounded=1;whiteSpace=wrap;html=1;fillColor={fill};strokeColor={stroke};strokeWidth=2;fontSize=14;fontStyle=1;'
    })
    ET.SubElement(c, 'mxGeometry', {'x': str(x), 'y': str(y), 'width': str(w), 'height': str(h), 'as': 'geometry'})

def arrow(id, src, tgt, lbl=''):
    c = ET.SubElement(root, 'mxCell', {
        'id': id, 'value': lbl, 'edge': '1', 'parent': '1', 'source': src, 'target': tgt,
        'style': 'edgeStyle=orthogonalEdgeStyle;rounded=1;html=1;strokeWidth=2;fontSize=12;'
    })
    ET.SubElement(c, 'mxGeometry', {'relative': '1', 'as': 'geometry'})

def diamond(id, val, x, y, w, h):
    c = ET.SubElement(root, 'mxCell', {
        'id': id, 'value': val, 'vertex': '1', 'parent': '1',
        'style': 'rhombus;whiteSpace=wrap;html=1;fillColor=#fff2cc;strokeColor=#d6b656;strokeWidth=2;fontSize=14;fontStyle=1;'
    })
    ET.SubElement(c, 'mxGeometry', {'x': str(x), 'y': str(y), 'width': str(w), 'height': str(h), 'as': 'geometry'})

# Title
t = ET.SubElement(root, 'mxCell', {
    'id': 'title', 'value': 'SAR Generator - 7-Agent Pipeline', 'vertex': '1', 'parent': '1',
    'style': 'text;html=1;strokeColor=none;fillColor=none;align=center;fontSize=28;fontStyle=1;'
})
ET.SubElement(t, 'mxGeometry', {'x': '400', 'y': '30', 'width': '800', 'height': '40', 'as': 'geometry'})

# Layout
y, gap = 140, 160
x1, x2, x3, x4, x5 = 100, 350, 600, 850, 1100
w, h = 200, 90

# Agents
box('input', 'Input Files\\n(S3/Local)', x1, y, w, h, '#e1d5e7', '#9673a6')
box('agent1', 'Agent 1\\nIngestion\\nML', x2, y, w, h, '#d5e8d4', '#82b366')
diamond('dec1', 'SAR\\nWorthy?', x3, y+5, 120, 80)
box('end', 'END\\n(No Cost)', x3-40, y+140, 180, 60, '#f8cecc', '#b85450')
box('mask', 'Masking\\nPII', x4, y, w, h, '#e1d5e7', '#9673a6')
box('agent2', 'Agent 2\\nPlanner', x4, y+gap, w, h, '#d5e8d4', '#82b366')
diamond('dec2', 'Enrich?', x4+40, y+gap*2, 120, 80)
box('agent4', 'Agent 4\\nEnrichment', x3, y+gap*2, w, h, '#dae8fc', '#6c8ebf')
box('agent3', 'Agent 3\\nTypology', x3, y+gap*3, w, h, '#d5e8d4', '#82b366')
box('agent5', 'Agent 5\\nNarrative', x4, y+gap*3, w, h, '#d5e8d4', '#82b366')
box('agent6', 'Agent 6\\nJudge', x4, y+gap*4, w, h, '#fff2cc', '#d6b656')
diamond('dec3', 'Pass?', x4+40, y+gap*5, 120, 80)
box('unmask', 'Unmask\\nPII', x5, y+gap*5-10, w, 70, '#e1d5e7', '#9673a6')
box('agent7', 'Agent 7\\nHuman', x5, y+gap*5+100, w, h, '#dae8fc', '#6c8ebf')

# Arrows
arrow('a1', 'input', 'agent1')
arrow('a2', 'agent1', 'dec1')
arrow('a3', 'dec1', 'end', 'NO')
arrow('a4', 'dec1', 'mask', 'YES')
arrow('a5', 'mask', 'agent2')
arrow('a6', 'agent2', 'dec2')
arrow('a7', 'dec2', 'agent4', 'YES')
arrow('a8', 'agent4', 'agent3')
arrow('a9', 'dec2', 'agent3', 'NO')
arrow('a10', 'agent3', 'agent5')
arrow('a11', 'agent5', 'agent6')
arrow('a12', 'agent6', 'dec3')
arrow('a13', 'dec3', 'agent5', 'REV')
arrow('a14', 'dec3', 'unmask', 'PASS')
arrow('a15', 'unmask', 'agent7')

# Save
xml_str = ET.tostring(mxfile, encoding='unicode')
dom = minidom.parseString(xml_str)
pretty = dom.toprettyxml(indent='  ')
lines = [l for l in pretty.split('\n') if l.strip()]

with open('SAR_Workflow_Clean.drawio', 'w', encoding='utf-8') as f:
    f.write('\n'.join(lines))

print('✓ Created: SAR_Workflow_Clean.drawio')
print('✓ Open in draw.io and export as PNG')
