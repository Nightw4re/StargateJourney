package net.povstalec.sgjourney.common.sgjourney;

public final class GeneDetectorRules
{
    private GeneDetectorRules() {}

    public static int nextStrength(int signalStrength, int newSignalStrength)
    {
        if (newSignalStrength > signalStrength || newSignalStrength == 0)
            return newSignalStrength;
        return signalStrength;
    }

    public static boolean shouldScan(boolean powered, int signalStrength, int newSignalStrength)
    {
        return powered && signalStrength == newSignalStrength;
    }
}
