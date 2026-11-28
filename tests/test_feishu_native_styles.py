import unittest

from feishu_native_styles import native_cells_layout, native_dimensions_layout


class NativeSheetStylesTests(unittest.TestCase):
    def test_maps_actual_cell_axes_and_styles_without_trusting_a_contiguous_matrix(self):
        # larksuite/cli v1.0.99: shortcuts/sheets/execute_paths_test.go (CondFormatResultGet).
        source = dict(ranges=[dict(actual_range='B15:F17', row_indices=[15,17], col_indices=['B','D','F'],
                                   cells=[[{}, dict(cell_styles=dict(background_color='#ffeabc'))],
                                          [{}, {}, dict(value='稿件',cell_styles=dict(font_color='#FF0000',font_weight='bold',
                                                   font_line='line-through',vertical_alignment='middle',horizontal_alignment='right'))]])])
        rows = [[''] * 5 for _ in range(3)]
        self.assertEqual(native_cells_layout(source, 15, 2, rows), {
            '0,2':dict(bg='#FFEABC'), '2,4':dict(color='#FF0000',bold=True,strike=True,valign='middle',align='right')})
        self.assertIsNone(native_cells_layout(dict(source, has_more=True), 15, 2, rows))
        source['ranges'][0]['truncated'] = True
        self.assertIsNone(native_cells_layout(source, 15, 2, rows))

    def test_empty_success_is_distinct_from_malformed_response(self):
        rows = [['文字']]
        self.assertEqual(native_cells_layout(dict(ranges=[dict(row_indices=[1], col_indices=['A'], cells=[[{}]])]),1,1,rows), {})
        self.assertIsNone(native_cells_layout(dict(ranges=[dict(row_indices=[], col_indices=['A'], cells=[[{}]])]),1,1,rows))
        self.assertEqual(native_dimensions_layout(dict(row_heights=[], col_widths=[]),1,1,rows), {})
        self.assertIsNone(native_dimensions_layout(dict(error='forbidden'),1,1,rows))

    def test_official_sheet_structure_spans_are_inclusive_and_in_pixels(self):
        # larksuite/cli v1.0.99: skills/lark-sheets/scripts/lark_chart_quality_check.py, build_layout().
        source = dict(sheets=[dict(sheet_id='other',row_heights=[],col_widths=[]),
                              dict(sheet_id='script',row_heights=[dict(rows='1:17',height=27),dict(rows='18',height=140)],
                                   column_widths=[dict(cols='A:B',width=90),dict(cols='C:F',width='220')])])
        rows = [['','',''] for _ in range(4)]
        self.assertEqual(native_dimensions_layout(source,16,2,rows,'script'), {
            'heights':{'0':27,'1':27,'2':140}, 'widths':{'0':90,'1':220,'2':220}})
        self.assertIsNone(native_dimensions_layout(source,16,2,rows,'unrelated'))


if __name__ == '__main__':
    unittest.main()
