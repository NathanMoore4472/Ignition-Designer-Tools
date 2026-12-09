package dev.ignsnippets.designertools.designer;

import java.lang.reflect.Array;

import com.inductiveautomation.ignition.common.Dataset;
import com.inductiveautomation.ignition.common.model.values.QualifiedValue;

/** Turns tag values into clipboard text, close to how a script printing readBlocking results shows them. */
final class ValueFormat {

    private ValueFormat() {
    }

    /** Like printing readBlocking(...)[0]: "[value, quality, timestamp]". */
    static String qualified(QualifiedValue qv) {
        if (qv == null) {
            return "None";
        }
        return "[" + inline(qv.getValue()) + ", " + qv.getQuality() + ", " + qv.getTimestamp() + "]";
    }

    /**
     * Like readBlocking(...)[0].value. Datasets become tab-separated text with a header row, so they paste
     * straight into a spreadsheet; arrays become [a, b, c].
     */
    static String value(Object v) {
        if (v instanceof Dataset) {
            return tsv((Dataset) v);
        }
        return inline(v);
    }

    private static String inline(Object v) {
        if (v == null) {
            return "None";
        }
        if (v.getClass().isArray()) {
            StringBuilder sb = new StringBuilder("[");
            for (int i = 0; i < Array.getLength(v); i++) {
                if (i > 0) {
                    sb.append(", ");
                }
                sb.append(inline(Array.get(v, i)));
            }
            return sb.append(']').toString();
        }
        if (v instanceof Boolean) {
            return ((Boolean) v) ? "True" : "False";
        }
        return v.toString();
    }

    private static String tsv(Dataset ds) {
        StringBuilder sb = new StringBuilder(String.join("\t", ds.getColumnNames()));
        for (int r = 0; r < ds.getRowCount(); r++) {
            sb.append('\n');
            for (int c = 0; c < ds.getColumnCount(); c++) {
                if (c > 0) {
                    sb.append('\t');
                }
                Object cell = ds.getValueAt(r, c);
                sb.append(cell == null ? "" : inline(cell).replace('\t', ' ').replace('\n', ' '));
            }
        }
        return sb.toString();
    }
}
